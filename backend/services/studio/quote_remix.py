"""Optional text-model suggestions for a Studio edit. No draft writes or model-authored cuts."""
from math import floor

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from backend.core.failure_attribution import ModelResponseInvalid
from backend.services.studio import intelligence

_PROMPT = """你负责从访谈中摘选最贴合用户主题的原话，不是给所有句子排序。只选最相关的1到2句；没给主题则选最能体现核心观点的几句。补足必要上下文，避免断章取义。
所有 locked=true 的句子必须保留，首条锁定就用它开场。总时长不超过 limit 秒，0 为不限时长。
输出格式 {"order":[整数编号,整数编号],"reason":"一句简短理由"}。编号必须来自 number，按播放顺序，不重复。不要输出时间、原文或其他字段。"""


class QuoteCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, str_strip_whitespace=True)
    number: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=1000)
    duration: float = Field(gt=0)
    locked: bool = False


class QuoteRemixRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    topic: str = Field(default="", max_length=300)
    limit: int
    quotes: list[QuoteCandidate] = Field(min_length=1, max_length=120)

    @property
    def budget(self) -> float:
        # Match the editor: duration already rounds up to whole frames. Reserve
        # another 1/24 s for the output.
        return self.limit - 1 / 24 if self.limit else 0

    @model_validator(mode="after")
    def check_selection(self):
        if self.limit not in (0, 15, 30, 60):
            raise ValueError("请使用支持的重剪时长")
        if len({q.number for q in self.quotes}) != len(self.quotes):
            raise ValueError("原话编号不能重复")
        locked = [q for q in self.quotes if q.locked]
        minimum = sum(q.duration for q in locked) or min(q.duration for q in self.quotes)
        if len(locked) > 30 or (self.limit and minimum > self.budget + 1e-6):
            raise ValueError("原话无法放入目标时长或超过片段数上限，请调整后再试")
        return self


class QuoteRemixSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    order: list[int] = Field(min_length=1, max_length=30)
    reason: str = Field(default="", max_length=300)


def suggest(body: QuoteRemixRequest) -> QuoteRemixSuggestion:
    # A concise ceiling in milliseconds is easier for the model to follow.
    payload = body.model_dump()
    payload["limit"] = floor(body.budget * 1000) / 1000
    for quote in payload["quotes"]:
        quote["duration"] = round(quote["duration"], 3)
    # The editor only discloses the configured text connection for these captions.
    reply = intelligence.text_json(_PROMPT, payload, allow_backup_connections=False)
    try:
        suggestion = QuoteRemixSuggestion.model_validate(reply)
    except ValidationError:
        raise ModelResponseInvalid("原话重剪方案格式无效，请重试") from None

    quotes = {q.number: q for q in body.quotes}
    selected = set(suggestion.order)
    if (
        len(selected) != len(suggestion.order)
        or not selected.issubset(quotes)
        or any(q.locked and q.number not in selected for q in body.quotes)
        or (body.limit and sum(quotes[n].duration for n in selected) > body.budget + 1e-6)
    ):
        raise ModelResponseInvalid("原话重剪方案与所选内容或目标时长不符，请重试")
    return suggestion
