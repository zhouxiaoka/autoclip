"""
数据库配置
包含数据库连接、会话管理和依赖注入
"""

import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError as SAOperationalError
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool, QueuePool
from sqlalchemy.engine import make_url
from typing import Generator
from backend.models.base import Base

# 数据库配置
DATABASE_URL = os.getenv(
    "DATABASE_URL", 
    "sqlite:///autoclip.db"
)

# 如果没有设置环境变量，使用配置函数获取数据库URL
if DATABASE_URL == "sqlite:///autoclip.db":
    try:
        from .config import get_database_url
        DATABASE_URL = get_database_url()
    except ImportError:
        # 如果导入失败，保持默认值
        pass

def is_memory_sqlite(database_url: str) -> bool:
    url = make_url(database_url)
    return url.get_backend_name() == 'sqlite' and (not url.database or url.database == ':memory:' or url.query.get('mode') == 'memory')


def sqlite_engine_kwargs(database_url: str) -> dict:
    if is_memory_sqlite(database_url):
        return {'poolclass': StaticPool}
    # Bounded short-lived QueuePool avoids per-query handle open/close churn under Windows
    # Defender (disk i/o error / AM) while keeping connection count tightly capped.
    return {
        'poolclass': QueuePool,
        'pool_size': 8,
        'max_overflow': 24,
        'pool_timeout': 30,
        'pool_recycle': 300,
    }


# File-backed databases use separate connections; in-memory databases keep one.
def create_database_engine(database_url):
    url = make_url(database_url)
    if url.get_backend_name() != 'sqlite':
        return create_engine(database_url, pool_pre_ping=True, pool_recycle=300, echo=False)
    in_memory = is_memory_sqlite(database_url)
    database_engine = create_engine(
        database_url,
        connect_args={'check_same_thread': False, 'timeout': 30},
        **sqlite_engine_kwargs(database_url),
        pool_pre_ping=True,
        echo=False,
    )
    if not in_memory:
        wal_lock = threading.Lock()
        wal_initialized = {'done': False}

        def _ensure_wal(dbapi_connection):
            if wal_initialized['done']:
                return
            with wal_lock:
                if wal_initialized['done']:
                    return
                cursor = dbapi_connection.cursor()
                try:
                    cursor.execute('PRAGMA busy_timeout=0')
                    row = cursor.execute('PRAGMA journal_mode').fetchone()
                    mode = row[0] if row else ''
                    if str(mode).lower() != 'wal':
                        wal_row = cursor.execute('PRAGMA journal_mode=WAL').fetchone()
                        if wal_row and str(wal_row[0]).lower() == 'wal':
                            wal_initialized['done'] = True
                    else:
                        wal_initialized['done'] = True
                except sqlite3.OperationalError as error:
                    # Windows transient lock / IO / sharing errors must not fail the request
                    # when initializing optional WAL mode (PYTHON-FASTAPI-1C / -81).
                    code = getattr(error, 'sqlite_errorcode', 0) & 0xff
                    logging.getLogger(__name__).info('SQLite WAL initialization deferred (code=%s)', code)
                finally:
                    try:
                        cursor.execute('PRAGMA busy_timeout=30000')
                    except sqlite3.OperationalError:
                        pass
                    cursor.close()

        @event.listens_for(database_engine, 'connect')
        def sqlite_pragmas(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute('PRAGMA busy_timeout=30000')
            finally:
                cursor.close()
            _ensure_wal(dbapi_connection)

        @event.listens_for(database_engine, 'checkout')
        def sqlite_checkout_wal(dbapi_connection, _record, _proxy):
            if not wal_initialized['done']:
                _ensure_wal(dbapi_connection)
    return database_engine


_SQLITE_TRANSIENT_MARKERS = (
    'database is locked',
    'database is busy',
    'database table is locked',
    'database schema is locked',
    'disk i/o error',
    'unable to open database file',
)
_SQLITE_TRANSIENT_ERRCODES = frozenset({5, 6, 10})  # SQLITE_BUSY, SQLITE_LOCKED, SQLITE_IOERR
_SQLITE_CORRUPT_MARKERS = (
    'database disk image is malformed',
    'file is not a database',
)
_SQLITE_RETRY_DELAYS = (0.08, 0.2, 0.45)


def is_transient_sqlite_operational_error(exc: BaseException) -> bool:
    """True for transient SQLite lock/busy/I/O errors worth a short retry (8N/8P/92/8V/AM)."""
    if not isinstance(exc, (SAOperationalError, sqlite3.OperationalError)):
        return False
    msg = str(exc).lower()
    if any(marker in msg for marker in _SQLITE_CORRUPT_MARKERS):
        logging.getLogger(__name__).error(
            'SQLite database file appears corrupted (%s); backup/rebuild autoclip.db required',
            msg[:120],
        )
        return False
    orig = getattr(exc, 'orig', exc)
    errcode = getattr(orig, 'sqlite_errorcode', None)
    if isinstance(errcode, int) and (errcode & 0xff) in _SQLITE_TRANSIENT_ERRCODES:
        return True
    return any(marker in msg for marker in _SQLITE_TRANSIENT_MARKERS)


class RetryingSQLiteSession(Session):
    """Session that retries read-only SELECT execute() and commit() on brief SQLite lock/IO contention."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._has_uncommitted_writes = False

    def flush(self, objects=None):
        if self.new or self.dirty or self.deleted:
            self._has_uncommitted_writes = True
        return super().flush(objects=objects)

    def rollback(self) -> None:
        self._has_uncommitted_writes = False
        return super().rollback()

    def execute(self, statement, params=None, *, execution_options=None, bind_arguments=None, _parent_execute_state=None, _add_event=None):
        # Retry pure SELECT statements whenever no uncommitted writes exist in this session
        # (including subsequent SELECTs inside a read-only autobegin transaction), so a rollback
        # can never discard earlier writes inside a multi-statement write transaction.
        is_select = bool(getattr(statement, 'is_select', False))
        if not is_select and type(statement).__name__ == 'TextClause':
            sql_head = str(statement).lstrip().upper()
            is_select = sql_head.startswith('SELECT ') or sql_head.startswith('WITH ')
        if not is_select:
            self._has_uncommitted_writes = True
        can_retry = (
            is_select
            and not self._has_uncommitted_writes
            and not (self.new or self.dirty or self.deleted)
        )
        for attempt, delay in enumerate((*_SQLITE_RETRY_DELAYS, None)):
            try:
                return super().execute(
                    statement,
                    params=params,
                    execution_options=execution_options or {},
                    bind_arguments=bind_arguments,
                    _parent_execute_state=_parent_execute_state,
                    _add_event=_add_event,
                )
            except (SAOperationalError, sqlite3.OperationalError) as exc:
                if not can_retry or delay is None or not is_transient_sqlite_operational_error(exc):
                    raise
                logging.getLogger(__name__).warning(
                    'Transient SQLite OperationalError on execute (attempt %d/%d), retrying in %.2fs',
                    attempt + 1,
                    len(_SQLITE_RETRY_DELAYS),
                    delay,
                )
                try:
                    self.rollback()
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(delay)

    def commit(self) -> None:
        had_tx = self.in_transaction()
        for attempt, delay in enumerate((*_SQLITE_RETRY_DELAYS, None)):
            try:
                super().commit()
                self._has_uncommitted_writes = False
                return
            except (SAOperationalError, sqlite3.OperationalError) as exc:
                if delay is None or not is_transient_sqlite_operational_error(exc):
                    raise
                # If an active transaction was rolled back / deactivated during flush,
                # retrying super().commit() would commit an empty transaction and drop rows.
                if had_tx and not self.in_transaction():
                    raise
                logging.getLogger(__name__).warning(
                    'Transient SQLite OperationalError on commit (attempt %d/%d), retrying in %.2fs',
                    attempt + 1,
                    len(_SQLITE_RETRY_DELAYS),
                    delay,
                )
                time.sleep(delay)


engine = create_database_engine(DATABASE_URL)

# 创建会话工厂
SessionLocal = sessionmaker(
    class_=RetryingSQLiteSession,
    autocommit=False,
    autoflush=False,
    bind=engine
)

def get_db() -> Generator[Session, None, None]:
    """
    数据库会话依赖注入
    用于FastAPI的依赖注入系统
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """短生命周期会话。不要用 next(get_db())：生成器被丢掉时 finally 不会马上执行，连接不归还。"""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        raise
    finally:
        db.close()

def create_tables():
    """创建所有数据库表，并清洗项目表里当前代码无法识别的枚举值。"""
    Base.metadata.create_all(bind=engine)
    _normalize_project_enums()


def _normalize_project_enums():
    try:
        from backend.core.project_enum_migration import normalize_legacy_project_enums
        normalize_legacy_project_enums(engine)
    except Exception:
        logging.getLogger(__name__).exception("清洗项目枚举旧值失败")


def drop_tables():
    """删除所有数据库表"""
    Base.metadata.drop_all(bind=engine)

def reset_database():
    """重置数据库"""
    drop_tables()
    create_tables()

from sqlalchemy import text

def test_connection() -> bool:
    """测试数据库连接"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).fetchone()
        return True
    except Exception as e:
        print(f"数据库连接测试失败: {e}")
        return False

# 数据库初始化
def init_database():
    """初始化数据库"""
    print("正在初始化数据库...")
    
    # 测试连接
    if not test_connection():
        print("❌ 数据库连接失败")
        return False
    
    # 创建表
    try:
        create_tables()
        print("✅ 数据库表创建成功")
        return True
    except Exception as e:
        print(f"❌ 数据库表创建失败: {e}")
        return False

if __name__ == "__main__":
    # 直接运行此文件时初始化数据库
    init_database()
