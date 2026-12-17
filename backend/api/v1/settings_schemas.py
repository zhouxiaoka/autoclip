"""Pydantic schemas for /api/v1/settings/* endpoints."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, validator

from backend import __version__
from backend.services import ai_model_settings as ai_models


class ModelSettingsUpdate(ai_models.ModelSettings):
    edited_fields: set[str] | None = None


class ConnectionModelsRequest(BaseModel):
    connection: ai_models.Connection
    refresh: bool = False


class ConnectionTestRequest(BaseModel):
    connection: ai_models.Connection
    model: str = Field(min_length=1, max_length=200)
    vision: bool = False
    purpose: Literal['analysis', 'vision', 'cover', 'transcription'] = 'analysis'
    probe_kind: Literal['quick', 'trial'] = 'quick'
    language: Literal['zh', 'en'] = 'zh'


class BasicSettings(BaseModel):
    """基础设置"""
    app_name: str = Field(default="AutoClip Desktop", description="应用名称")
    app_version: str = Field(default=__version__, description="应用版本")
    debug_mode: bool = Field(default=False, description="调试模式")
    auto_start: bool = Field(default=True, description="自动启动")


class ServiceSettings(BaseModel):
    """服务设置"""
    host: str = Field(default="127.0.0.1", description="服务主机")
    port: int = Field(default=8000, description="服务端口")
    max_memory_usage: int = Field(default=2048, description="最大内存使用(MB)")

    @validator('port')
    def validate_port(cls, v):
        if not 1024 <= v <= 65535:
            raise ValueError('端口号必须在1024-65535之间')
        return v

    @validator('max_memory_usage')
    def validate_memory(cls, v):
        if not 512 <= v <= 8192:
            raise ValueError('内存使用限制必须在512-8192MB之间')
        return v


class ApiKeys(BaseModel):
    """API密钥设置"""
    model_config = ConfigDict(hide_input_in_errors=True)
    dashscope: str = Field(default="", description="通义千问API密钥")
    openai: str = Field(default="", description="OpenAI API密钥")
    gemini: str = Field(default="", description="Gemini API密钥")
    siliconflow: str = Field(default="", description="SiliconFlow API密钥（已不再作为独立提供商，仅兼容旧配置）")
    deepseek: str = Field(default="", description="DeepSeek 官方 API密钥")
    kimi: str = Field(default="", description="Kimi / 月之暗面 API密钥")
    glm: str = Field(default="", description="智谱 GLM API密钥")
    grok: str = Field(default="", description="xAI Grok API密钥")
    infistar: str = Field(default="", description="Infistar 无限星河 API密钥")
    api88: str = Field(default="", description="88API API密钥")
    apimart: str = Field(default="", description="APIMart API密钥")
    cometapi: str = Field(default="", description="CometAPI API密钥")
    novita: str = Field(default="", description="Novita AI API密钥")
    poyo: str = Field(default="", description="PoYo AI API密钥")
    seed: str = Field(default="", description="火山方舟 Seed / 豆包 API密钥")
    jimeng_access: str = Field(default="", description="即梦AI访问密钥")
    jimeng_secret: str = Field(default="", description="即梦AI秘密密钥")


class ApiSettings(BaseModel):
    """API设置"""
    api_keys: ApiKeys = Field(default_factory=ApiKeys, description="API密钥")
    api_provider: str = Field(
        default="dashscope",
        description="当前 LLM 提供商（dashscope / openai / gemini / deepseek / seed / kimi / glm / grok / infistar / api88 / apimart，或本地预设 ollama / lmstudio）",
    )
    api_base_url: str = Field(
        default="",
        description="OpenAI 兼容接口地址；provider=openai 时空为官方地址，本地预设为空时用预设默认地址",
    )
    api_model: str = Field(default="qwen-plus", description="默认模型")
    api_max_tokens: int = Field(default=4096, description="最大Token数")
    api_timeout: int = Field(default=30, description="API超时时间(秒)")

    @validator('api_timeout')
    def validate_timeout(cls, v):
        if not 5 <= v <= 300:
            raise ValueError('API超时时间必须在5-300秒之间')
        return v


class ProcessingSettings(BaseModel):
    """处理设置"""
    processing_chunk_size: int = Field(default=5000, description="处理块大小")
    processing_min_score: float = Field(default=0.7, description="最小评分阈值")
    processing_max_clips: int = Field(default=5, description="合集最大切片数")
    processing_max_retries: int = Field(default=3, description="最大重试次数")

    @validator('processing_chunk_size')
    def validate_chunk_size(cls, v):
        if not 1000 <= v <= 10000:
            raise ValueError('处理块大小必须在1000-10000之间')
        return v

    @validator('processing_min_score')
    def validate_min_score(cls, v):
        if not 0.1 <= v <= 1.0:
            raise ValueError('最小评分阈值必须在0.1-1.0之间')
        return v


class LogSettings(BaseModel):
    """日志设置"""
    log_level: str = Field(default="INFO", description="日志级别")
    log_retention_days: int = Field(default=7, description="日志保留天数")

    @validator('log_level')
    def validate_log_level(cls, v):
        if v not in ['DEBUG', 'INFO', 'WARNING', 'ERROR']:
            raise ValueError('日志级别必须是DEBUG、INFO、WARNING或ERROR')
        return v

    @validator('log_retention_days')
    def validate_retention_days(cls, v):
        if not 1 <= v <= 30:
            raise ValueError('日志保留天数必须在1-30天之间')
        return v


class PathSettings(BaseModel):
    """路径设置"""
    data_directory: str = Field(description="数据目录")
    cache_directory: str = Field(description="缓存目录")
    temp_directory: str = Field(description="临时目录")


class UpdateDataDirRequest(BaseModel):
    """更新数据目录请求"""
    new_data_directory: str = Field(description="新的数据目录路径")
    migrate: bool = Field(default=True, description="是否迁移旧目录数据")


class DesktopSettings(BaseModel):
    """完整的Desktop设置"""
    basic: BasicSettings = Field(default_factory=BasicSettings)
    service: ServiceSettings = Field(default_factory=ServiceSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    processing: ProcessingSettings = Field(default_factory=ProcessingSettings)
    logs: LogSettings = Field(default_factory=LogSettings)
    paths: PathSettings | None = Field(default=None, description="路径设置")


class TestApiRequest(BaseModel):
    provider: str
    api_key: str = ""
    base_url: str | None = None   # 仅 openai：兼容接口地址
    model: str | None = None      # 用哪个模型发测试请求（兼容接口必须是服务端真有的模型名）
