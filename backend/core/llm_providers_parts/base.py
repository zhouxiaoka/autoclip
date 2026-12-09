"""Core LLM provider types, dataclasses, and abstract base class."""
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional


def _lp():
    from backend.core import llm_providers

    return llm_providers


class ProviderType(Enum):
    """模型提供商类型"""

    DASHSCOPE = "dashscope"  # 阿里通义千问
    OPENAI = "openai"  # OpenAI
    CHATGPT_SUBSCRIPTION = "chatgpt_subscription"  # Sign in with ChatGPT 订阅
    GEMINI = "gemini"  # Google Gemini
    SILICONFLOW = "siliconflow"  # 硅基流动


@dataclass
class ModelInfo:
    """模型信息"""

    name: str
    display_name: str
    provider: ProviderType
    max_tokens: int
    cost_per_token: Optional[float] = None
    description: Optional[str] = None


@dataclass
class LLMResponse:
    """LLM响应"""

    content: str
    usage: Optional[Dict[str, Any]] = None
    model: Optional[str] = None
    finish_reason: Optional[str] = None


def _catalog_model_infos(provider_type: ProviderType) -> List[ModelInfo]:
    """从 model_catalog 的内置名单生成 ModelInfo，避免各 provider 再手写一份过期列表。"""
    from backend.core.model_catalog import curated_models

    return [
        ModelInfo(name=name, display_name=name, provider=provider_type, max_tokens=128000)
        for name in curated_models(provider_type.value)
    ]


class LLMProvider(ABC):
    """LLM提供商抽象基类"""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        raw = cls.__dict__.get("call")
        if raw is None or getattr(raw, "_llm_telemetry", False):
            return

        def wrapped(self, prompt: str, input_data: Any = None, **call_kwargs):
            from backend.core.llm_telemetry import observe_provider_call
            from backend.services.obs.billing import is_obs

            method = LLMProvider._obs_call if is_obs() else raw
            return observe_provider_call(self, method, prompt, input_data, **call_kwargs)

        wrapped._llm_telemetry = True  # type: ignore[attr-defined]
        cls.call = wrapped  # type: ignore[method-assign]

    def __init__(self, api_key: str, model_name: str, **kwargs):
        self.api_key = api_key
        self.model_name = model_name
        self.kwargs = kwargs

    def _obs_call(self, prompt, input_data=None, **kwargs):
        from backend.core.llm_stream import from_chat_json
        from backend.core.provider_endpoint import official_chat_url
        from backend.services.obs.billing import CallPaused, chat

        lp = _lp()
        base = getattr(self, "base_url", "")
        if not base:
            if isinstance(self, lp.OpenAIProvider):
                base = lp.OPENAI_OFFICIAL_BASE_URL
            elif isinstance(self, lp.GeminiProvider):
                base = official_chat_url("gemini") or ""
        if not base:
            raise CallPaused("OBS requires a configured chat endpoint", code="bad_endpoint")
        model = self.request_model()
        payload = lp.token_param_kwargs(
            model,
            base,
            lp._ollama_thinking_chat_kwargs(
                base,
                lp.guarded_chat_kwargs(
                    base,
                    {
                        **kwargs,
                        "stream": True,
                        "model": model,
                        "messages": [{"role": "user", "content": self._build_full_input(prompt, input_data)}],
                    },
                ),
            ),
        )
        result = from_chat_json(chat("analysis", base, payload, self.api_key, lp._http_timeout(180)))
        return LLMResponse(result.content, result.usage, model, result.finish_reason)

    def request_model(self) -> str:
        """Model for this request only. Never writes ``self.model_name``."""
        from backend.core.llm_degrade import bound_request_model

        return bound_request_model(self.model_name)

    @abstractmethod
    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        """调用模型API"""
        pass

    @abstractmethod
    def test_connection(self) -> bool:
        """测试API连接"""
        pass

    @abstractmethod
    def get_available_models(self) -> List[ModelInfo]:
        """获取可用模型列表"""
        pass

    def close(self) -> None:
        """Release underlying HTTP connection pools if any (default no-op)."""
        return None

    def _build_full_input(self, prompt: str, input_data: Any = None) -> str:
        """构建完整的输入"""
        if input_data:
            if isinstance(input_data, (dict, list, tuple)):
                # Compact JSON: indentation adds ~10 tokens per subtitle row for no gain.
                return f"{prompt}\n\n输入内容：\n{json.dumps(input_data, ensure_ascii=False, default=str)}"
            else:
                return f"{prompt}\n\n输入内容：\n{input_data}"
        return prompt
