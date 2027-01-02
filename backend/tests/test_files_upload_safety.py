"""Regression tests for upload safety and cleanup bounds in files.py (#1433)."""

import ast
import io
from pathlib import Path


class _FakeHTTPException(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _load_copy_helper():
    src = Path(__file__).resolve().parents[1] / "api" / "v1" / "files.py"
    text = src.read_text(encoding="utf-8")
    tree = ast.parse(text)
    mod = ast.Module(body=[], type_ignores=[])
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_UPLOAD_CHUNK_BYTES" for t in node.targets
        ):
            mod.body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == "_copy_upload_with_limit":
            mod.body.append(node)
    ns = {"HTTPException": _FakeHTTPException}
    exec(compile(mod, str(src), "exec"), ns)
    return ns["_copy_upload_with_limit"], text


def test_copy_upload_with_limit_accepts_and_rejects():
    copy_helper, _ = _load_copy_helper()

    dst = io.BytesIO()
    written = copy_helper(io.BytesIO(b"hello"), dst, max_bytes=10)
    assert written == 5
    assert dst.getvalue() == b"hello"

    dst_over = io.BytesIO()
    try:
        copy_helper(io.BytesIO(b"0123456789ABCDEF"), dst_over, max_bytes=10)
        raise AssertionError("Expected 413 HTTPException")
    except _FakeHTTPException as exc:
        assert exc.status_code == 413


def test_files_py_safety_contracts():
    _, text = _load_copy_helper()

    assert "def upload_files(" in text
    assert "async def upload_files(" not in text
    assert "finally:" in text
    assert "tmp_path.unlink(missing_ok=True)" in text
    assert 'detail="文件上传失败"' in text
    assert 'detail=f"文件上传失败: {exc}"' not in text
    assert "keep_days: int = Query(30, ge=1)" in text
    assert "_ALLOWED_UPLOAD_EXTENSIONS" in text
    assert 'storage.save_file(tmp_path, safe_name, "raw")' in text
