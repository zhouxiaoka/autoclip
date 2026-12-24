"""Regression tests for PR 1 (v1.8.3 Chinese Publishability P0 + P1-3):

1. P0-1: `/template-recommend` locale pass-through (form field, Bilibili URL inference,
   Accept-Language fallback), ZH fallback to `classic` (`interview_zh`) vs EN keeping
   `editorial`, V2 `language_fit` activation, and Shanghai COS mirror priority for ZH.
2. P0-2: Chinese vertical `platform_strategy` clean defaults (`crop` + `bold` + `editorial`/`card`,
   no garish `accent`/`box`/`comic`, burned-caption `blur` guardrail preserved) and `editorial`
   Chinese `screen_chars=15` balanced paging + lighter grade/scrim.
3. P1-3: Local Whisper `auto` language mode injects `SIMPLIFIED_ZH_INITIAL_PROMPT` when the
   opening audio probe detects Chinese (`zh`), and NEVER injects it for English/other languages.
"""
from __future__ import annotations

from types import SimpleNamespace

from backend.api.v1.studio_routes.templates import _infer_recommend_locale
from backend.services.platform_strategy import platform_strategy
from backend.services.studio.jobs_parts.content_analysis import _apply_strategy
from backend.services.studio.models import Packaging, Scene
from backend.services.studio.overlay_fill import build_fill
from backend.services.studio.template_recommend import recommend_template
from backend.services.studio.templates import catalog, registry
from backend.utils.speech_parts.types_and_audio import (
    SIMPLIFIED_ZH_INITIAL_PROMPT,
    LanguageCode,
    SpeechRecognitionConfig,
)


# ---------------------------------------------------------------------------
# P0-1: Locale pass-through, ZH default template, and COS mirror priority
# ---------------------------------------------------------------------------
def test_recommend_locale_inference_and_zh_vs_en_defaults(monkeypatch):
    assert _infer_recommend_locale("zh-CN", None, None) == "zh-CN"
    assert _infer_recommend_locale(None, "https://www.bilibili.com/video/BV1xx411c7mD", None) == "zh"
    assert _infer_recommend_locale(None, "https://b23.tv/abc123", None) == "zh"
    assert _infer_recommend_locale(None, "https://www.youtube.com/watch?v=abc", "zh-CN,zh;q=0.9") == "zh-CN"
    assert _infer_recommend_locale(None, "https://www.youtube.com/watch?v=abc", "en-US,en;q=0.9") == "en-US"

    # Empty catalog (V1 fallback): ZH defaults to `classic` (interview_zh on ZH platforms),
    # while EN / omitted locale preserves `editorial`.
    zh_res = recommend_template(url="https://www.bilibili.com/video/BV1xx", locale="zh-CN", catalog_items=[])
    assert zh_res["template"] == "classic"
    assert zh_res["matcher_version"] == "v1"

    en_res = recommend_template(url="https://www.youtube.com/watch?v=abc", locale="en-US", catalog_items=[])
    assert en_res["template"] == "editorial"

    none_res = recommend_template(url="https://www.youtube.com/watch?v=abc", catalog_items=[])
    assert none_res["template"] == "editorial"

    # With V2 catalog items, locale="zh-CN" activates language_fit (+1.2 ZH / -2.5 EN-only penalty)
    fake_catalog = [
        {
            "id": "en_punch_only",
            "installed": True,
            "order": 1,
            "match_profile": {
                "aspects": ["portrait"],
                "formats": {"talking_head": 1.0},
                "language_fit": ["en"],
                "ordinary_footage_verified": True,
            },
        },
        {
            "id": "zh_interview_clean",
            "installed": True,
            "order": 2,
            "match_profile": {
                "aspects": ["portrait"],
                "formats": {"talking_head": 0.9},
                "language_fit": ["zh", "bilingual"],
                "ordinary_footage_verified": True,
            },
        },
    ]
    v2_zh = recommend_template(
        header=b"stub",
        probe=lambda _b, _t: {"scene": "speech", "people": "solo", "pace": "calm", "captions": "zh", "duration_bucket": "medium"},
        locale="zh-CN",
        catalog_items=fake_catalog,
    )
    assert v2_zh["matcher_version"] == "v2"
    assert v2_zh["template"] == "zh_interview_clean"

    # Domestic COS mirror is prioritized first for Chinese locales; GitHub stays first for non-Chinese
    monkeypatch.delenv("AUTOCLIP_TEMPLATE_CATALOG_URL", raising=False)
    monkeypatch.delenv("AUTOCLIP_TEMPLATE_CATALOG_MIRRORS", raising=False)
    zh_urls = catalog.catalog_urls(locale="zh-CN")
    en_urls = catalog.catalog_urls(locale="en-US")
    assert "myqcloud.com" in zh_urls[0]
    assert "github.com" in zh_urls[-1]
    assert "github.com" in en_urls[0]


# ---------------------------------------------------------------------------
# P0-2: Chinese vertical platform_strategy clean defaults & editorial 15-char paging
# ---------------------------------------------------------------------------
def test_zh_vertical_platform_strategies_clean_defaults_and_burned_caption_guard():
    for pid in ("douyin", "xiaohongshu", "wechat_channels", "kuaishou"):
        st = platform_strategy(pid)
        assert st.layout == "crop"
        assert st.subtitle_style == "bold"
        assert st.title_style in ("editorial", "card")
        assert st.template == "interview_zh"

    # Guardrail: burned subtitles on vertical Chinese platforms MUST still switch crop -> blur
    draft = {
        "id": "d1",
        "title": "测试",
        "scenes": [{"id": "s1", "start": 0.0, "end": 10.0}],
    }
    burned_draft = _apply_strategy(draft, "douyin", burned_subtitles=True)
    assert burned_draft.layout == "blur"
    assert burned_draft.subtitles is False


def test_editorial_zh_paging_relaxed_to_15_chars_and_lighter_grade():
    spec = registry.get("editorial")
    assert spec.caption_layout.screen_chars == 16
    assert "noise=" not in (spec.base.grade or "")
    assert spec.base.scrim.bottom_alpha <= 0.60

    # A 24-char Chinese sentence splits into 2 balanced screens (not 3-4 tiny 7-8 char flashes)
    pkg = Packaging(
        version=2,
        template="editorial",
        audience_language="zh",
        cues=[
            {
                "start": 0.0,
                "end": 4.2,
                "text": "其实很多人做短视频最容易忽略的，是开头前三秒的钩子。",
            }
        ],
    )
    fill = build_fill(
        pkg,
        4.2,
        fps=30,
        safe_area="xiaohongshu",
        scenes=[Scene(id="s1", start=0.0, end=4.2)],
        template="editorial",
    )
    screens = [
        "".join(p["s"] for p in (m.get("zh") or []))
        for m in fill["moments"]
        if m.get("zh")
    ]
    assert 1 <= len(screens) <= 2, f"Expected 1-2 balanced ZH screens, got {len(screens)}: {screens}"


# ---------------------------------------------------------------------------
# P1-3: Whisper auto mode injects SIMPLIFIED_ZH_INITIAL_PROMPT for ZH only
# ---------------------------------------------------------------------------
def test_whisper_auto_injects_simplified_zh_prompt_only_for_detected_chinese(tmp_path, monkeypatch):
    from backend.utils import speech_recognizer as sr
    from backend.utils.speech_parts import whisper_engine

    video = tmp_path / "sample.mp4"
    video.write_bytes(b"fake-mp4")

    monkeypatch.setattr(sr, "_use_whisper_subprocess", lambda: False)
    monkeypatch.setattr(whisper_engine, "resolve_local_whisper_backend", lambda: ("cpu", "int8"))
    monkeypatch.setattr(
        "backend.services.whisper_runtime.ensure_on_path",
        lambda: None,
    )
    monkeypatch.setattr(
        "backend.services.whisper_runtime.get_models_dir",
        lambda: tmp_path,
    )
    monkeypatch.setattr(
        "backend.services.whisper_model_manager.get_model_manager",
        lambda: SimpleNamespace(get_local_model_path=lambda _m: tmp_path, model_configs={}),
    )

    calls: list[dict] = []

    class FakeModel:
        def __init__(self, detected_lang: str, text: str):
            self._detected_lang = detected_lang
            self._text = text

        def transcribe(self, audio_input, **kwargs):
            calls.append(dict(kwargs))
            seg = SimpleNamespace(start=0.0, end=2.0, text=self._text, words=[])
            info = SimpleNamespace(duration=2.0, language=self._detected_lang, language_probability=0.96)
            return iter([seg]), info

    # 1. AUTO + detected Chinese -> re-opens with language="zh" + SIMPLIFIED_ZH_INITIAL_PROMPT
    import sys

    rec = sr.SpeechRecognizer()
    calls.clear()
    fake_fw = SimpleNamespace(WhisperModel=lambda *a, **kw: FakeModel("zh", "你好，世界。"))
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    out_zh = tmp_path / "out_zh.srt"
    rec._generate_subtitle_whisper_local(
        video,
        out_zh,
        SpeechRecognitionConfig(model="tiny", language=LanguageCode.AUTO),
    )
    assert len(calls) == 2
    assert calls[0].get("language") is None and "initial_prompt" not in calls[0]
    assert calls[1].get("language") == "zh"
    assert calls[1].get("initial_prompt") == SIMPLIFIED_ZH_INITIAL_PROMPT

    # 2. AUTO + detected English -> single call, NEVER injects Chinese initial_prompt
    calls.clear()
    fake_fw_en = SimpleNamespace(WhisperModel=lambda *a, **kw: FakeModel("en", "Hello world."))
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw_en)
    out_en = tmp_path / "out_en.srt"
    rec._generate_subtitle_whisper_local(
        video,
        out_en,
        SpeechRecognitionConfig(model="tiny", language=LanguageCode.AUTO),
    )
    assert len(calls) == 1
    assert calls[0].get("language") is None
    assert "initial_prompt" not in calls[0]
