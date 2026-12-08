"""Publishing-role evidence guard tests (local responses only, no model requests)."""

from __future__ import annotations

import pytest

from backend.services.studio import post_copy

pytestmark = pytest.mark.stdlib_only

PUBLIC_LINES = [
    ">> I I think we were trying to do too much on the product side. Uh and so there was",
    "like you know we and these were all things that were actually very good things to do. They were just not as good",
    "as the most important thing to do which was sort of push on the general capability of of the intelligence. Uh so",
    "we were doing things like a browser and Sora and we now have a very relentless focus on being this intelligent service",
    "to people and I think our models are they have gotten to be the best in the world and they will get much much better",
    "over the coming months and people are really doing remarkable things but that is what we should have been focused on",
    "and I should have been holding everybody to this is the one thing we'll not worry about these sort of side quests more",
]

COMPANY_LEADER_LINES = [
    "You said we did not have our best last 12",
    "months ever, which is mostly my fault,",
    "but we were about to have our best 12",
    "months What did you mean by it best 12",
    "months yet",
    "I think we clearly had some missteps as a",
    "company which will happen periodically I",
    "mean part of trying to make a portfolio",
    "of bes is that sometimes more of them",
    "work can sometimes less of them work, but",
    "I think both in terms of product",
    "direction and specifically on pretraining",
    "in research we fell behind where we",
    "wanted to be, I think.",
    "We are now executing not only the best we",
    "have ever executed, but the best of kind",
    "of any company in the space and it is",
    "very fun to like",
    "the upswing is more fun after the",
    "downswing, so just looking at the pace of",
    "model,",
]

ALIASES = {
    "zh": ("首席执行官", "前"),
    "en": ("chief executive officer", "former "),
    "ja": ("最高経営責任者", "元"),
    "ko": ("최고경영자", "전 "),
    "es": ("director ejecutivo", "antiguo "),
    "pt": ("diretor executivo", "antigo "),
    "ru": ("генеральный директор", "бывший "),
    "fr": ("directeur général", "ancien "),
}

COMPANY_LEADER_ALIASES = {
    "zh": ("公司负责人", "前"),
    "en": ("company leader", "former "),
    "ja": ("会社の責任者", "元"),
    "ko": ("회사 책임자", "전 "),
    "es": ("líder de la empresa", "antiguo "),
    "pt": ("líder da empresa", "antigo "),
    "ru": ("руководитель компании", "бывший "),
    "fr": ("dirigeant d'entreprise", "ancien "),
}


def _build(
    description: str,
    lines: list[str],
    *,
    title_hint: str = "Product focus",
    source: str = "",
    post_title: str = "Product focus",
    platforms: list[str] | None = None,
) -> dict:
    platforms = platforms or ["original"]
    calls = []

    def call(_prompt, payload):
        calls.append(payload)
        return {
            "posts": {
                p: {
                    "title": post_title,
                    "description": description,
                    "tags": ["Sora", "invented"],
                }
                for p in platforms
            }
        }

    result = post_copy.build_posts(
        title_hint, lines, platforms, source=source, call=call
    )
    assert len(calls) == 1, "Role rejection must not call the model again"
    assert result[platforms[0]]["title"] == post_title
    return result[platforms[0]]


@pytest.mark.parametrize(
    ("description", "lines", "kwargs", "expected_desc", "expected_tags"),
    [
        (
            "OpenAI前CEO承认：浏览器、Sora等都是‘支线任务’，真正该死磕的只有一件事——让AI更智能。你觉得什么是AI最该专注的核心能力？",
            PUBLIC_LINES,
            {
                "title_hint": "我们曾做太多产品，错了应专注智能服务",
                "post_title": "我们曾做了太多产品，错了",
            },
            "",
            ["Sora"],
        ),
        (
            "Acme former CEO says focus on intelligence.",
            ["We should focus on intelligence."],
            {},
            "",
            None,
        ),
        (
            "Former CEO shares product focus.",
            ["Focus on one product."],
            {"title_hint": "Former CEO interview"},
            "",
            None,
        ),
        (
            "前CEO反思产品方向。",
            ["Focus on one product."],
            {"source": "Known Interview Channel"},
            "",
            None,
        ),
        ("前CEO谈产品。", ["I am the CEO."], {}, "", None),
        (
            "前首席执行官谈产品。",
            ["A former chief executive officer talks about products."],
            {},
            "前首席执行官谈产品。",
            None,
        ),
        ("CEO谈产品。", ["I am a former CEO."], {}, "", None),
        (
            "首席执行官谈产品取舍。",
            ["Our chief executive officer talks about product focus."],
            {},
            "首席执行官谈产品取舍。",
            None,
        ),
        (
            "浏览器和 Sora 都很好，但应该先聚焦智能能力。",
            PUBLIC_LINES,
            {},
            "浏览器和 Sora 都很好，但应该先聚焦智能能力。",
            ["Sora"],
        ),
        ("前ＣＥＯ谈产品。", ["Only product focus is discussed."], {}, "", None),
        (
            "ＣＥＯ谈产品。",
            ["Our CEO talks about products."],
            {},
            "ＣＥＯ谈产品。",
            None,
        ),
        (
            "Archaeology and ocean science are fascinating.",
            ["Science is fascinating."],
            {},
            "Archaeology and ocean science are fascinating.",
            None,
        ),
        (
            "Revenue doubled last year.",
            ["We discuss our products."],
            {},
            "Revenue doubled last year.",
            None,
        ),
        (
            "公司负责人坦言：过去12个月在预训练研究上未达预期目标，但当前执行已成行业标杆。你认为技术追赶的关键是什么？",
            COMPANY_LEADER_LINES,
            {"title_hint": "我们曾在预训练研究上掉队", "post_title": "Research focus"},
            "",
            None,
        ),
        ("CEO discusses Sora.", ["Our company leader discusses Sora."], {}, "", None),
        (
            "We discuss company leadership development and Sora.",
            ["We discuss Sora as a company."],
            {},
            "We discuss company leadership development and Sora.",
            None,
        ),
        ("公司负责人讨论 Sora。", ["We discuss Sora as a company."], {}, "", ["Sora"]),
    ],
)
def test_role_and_leader_evidence_cases(
    description: str,
    lines: list[str],
    kwargs: dict,
    expected_desc: str,
    expected_tags: list[str] | None,
) -> None:
    post = _build(description, lines, **kwargs)
    assert post["description"] == expected_desc
    if expected_tags is not None:
        assert post["tags"] == expected_tags


@pytest.mark.parametrize("role", ["CTO", "CFO", "COO"])
def test_acronym_c_suite_roles_require_evidence(role: str) -> None:
    assert (
        _build(f"Former {role} shares lessons.", ["Product lessons."])["description"]
        == ""
    )
    assert (
        _build(f"{role} shares lessons.", [f"Our {role} shares lessons."])[
            "description"
        ]
        == f"{role} shares lessons."
    )


@pytest.mark.parametrize(
    "description",
    [
        "公司负责人坦言产品取舍。",
        "企业负责人坦言产品取舍。",
        "有限责任公司负责人坦言产品取舍。",
        "Company leader discusses Sora.",
    ],
)
def test_title_source_and_generic_we_cannot_supply_leader(description: str) -> None:
    post = _build(
        description,
        ["We discuss Sora as a company."],
        title_hint="公司负责人 / company leader",
        source="company leader",
    )
    assert post["description"] == ""
    assert post["tags"] == ["Sora", "invented"]


@pytest.mark.parametrize("former", [False, True])
def test_ceo_supports_generic_company_leader_in_same_time_scope(former: bool) -> None:
    source = ("former " if former else "") + "chief executive officer discusses Sora."
    supported = ("前" if former else "") + "公司负责人讨论 Sora。"
    unsupported = ("" if former else "前") + "公司负责人讨论 Sora。"
    assert _build(supported, [source])["description"] == supported
    assert _build(unsupported, [source])["description"] == ""


@pytest.mark.parametrize("locale", list(ALIASES))
@pytest.mark.parametrize("mode", ["unsupported", "supported", "former"])
def test_eight_locale_ceo_role_evidence(locale: str, mode: str) -> None:
    role, former = ALIASES[locale]
    description = (former + role if mode == "former" else role) + " / products."
    lines = {
        "unsupported": ["Only products are discussed."],
        "supported": ["The CEO discusses products."],
        "former": ["A former CEO discusses products."],
    }[mode]
    assert _build(description, lines)["description"] == (
        "" if mode == "unsupported" else description
    )


@pytest.mark.parametrize("locale", list(COMPANY_LEADER_ALIASES))
def test_eight_locale_company_leader_claims(locale: str) -> None:
    role, former = COMPANY_LEADER_ALIASES[locale]
    cur_text = role + " discusses Sora."
    former_text = former + role + " discusses Sora."
    assert _build(cur_text, ["We discuss Sora as a company."])["description"] == ""
    assert (
        _build(cur_text, ["Our company leader discusses Sora."])["description"]
        == cur_text
    )
    assert (
        _build("Company leader discusses Sora.", [cur_text])["description"]
        == "Company leader discusses Sora."
    )
    assert (
        _build(former_text, ["A former company leader discusses Sora."])["description"]
        == former_text
    )
    assert (
        _build(former_text, ["Our company leader discusses Sora."])["description"] == ""
    )
    assert (
        _build(cur_text, ["A former company leader discusses Sora."])["description"]
        == ""
    )


def test_multi_platform_retry_and_error_fallback() -> None:
    calls = []

    def multi_call(_prompt, payload):
        calls.append(payload)
        return {
            "posts": {
                p: {
                    "title": "Product focus",
                    "description": "Former CEO says focus.",
                    "tags": ["Sora"],
                }
                for p in payload["platforms"]
            }
        }

    posts = post_copy.build_posts(
        "Focus",
        ["Focus on intelligence and Sora."],
        list(post_copy.RULES),
        call=multi_call,
    )
    assert len(calls) == 1 and len(posts) == len(post_copy.RULES)
    assert all(
        p["description"] == "" and p["title"] == "Product focus" for p in posts.values()
    )

    retry_calls = []

    def retry_call(_prompt, payload):
        retry_calls.append(payload)
        return {
            "posts": {
                "tiktok": {
                    "title": "中文标题" if len(retry_calls) == 1 else "Product focus",
                    "description": "One product at a time.",
                    "tags": [],
                }
            }
        }

    retried = post_copy.build_posts(
        "标题", ["One product at a time."], ["tiktok"], call=retry_call
    )
    assert (
        len(retry_calls) == 2
        and retried["tiktok"]["description"] == "One product at a time."
    )

    err_calls = []

    def err_call(_prompt, payload):
        err_calls.append(payload)
        raise ValueError("local fixture")

    fallback = post_copy.build_posts(
        "Known title", ["source text"], ["original"], call=err_call
    )
    assert len(err_calls) == 2 and fallback["original"] == {
        "title": "Known title",
        "description": "",
        "tags": [],
    }
