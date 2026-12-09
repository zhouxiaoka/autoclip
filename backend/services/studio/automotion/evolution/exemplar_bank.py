"""Middle-Loop Positive Asset: SQLite-backed Style-RAG Exemplar Memory Bank for AutoMotion v8."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.core.path_utils import get_data_directory

if TYPE_CHECKING:
    from backend.services.studio.automotion.contracts import (
        ArtDirectionSpec,
        CognitiveCue,
        CognitivePlan,
        DiagnosticPatchSpec,
        FootageProfile,
    )

MIN_EXEMPLAR_SCORE = 9.2
MEMORY_DB_FILENAME = "automotion_memory.sqlite"

_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "humanities": (
        "历史", "人文", "哲学", "地理", "文学", "艺术", "求学", "城市", "迁徙", "古籍", "文明",
        "心理", "焦虑", "情绪", "潜意识", "内耗", "防御", "自我", "接纳", "执念",
        "history", "humanities", "geography", "literature", "philosophy", "city", "migration", "archive",
        "psychology", "psychological", "mental", "anxiety", "paradox", "emotion", "ego", "avoidance",
    ),
    "ai_tech": (
        "大模型", "人工智能", "算法", "算力", "推理", "基准", "神经网络", "芯片", "模型", "代码",
        "ai", "llm", "benchmark", "arc-agi", "neural", "compute", "algorithm", "reasoning", "gpu",
    ),
    "finance_business": (
        "经济", "金融", "财报", "利率", "国债", "通胀", "营收", "市场", "商业", "估值", "赤字",
        "finance", "economy", "market", "yield", "revenue", "inflation", "macro", "business", "fiscal",
    ),
    "medical_engineering": (
        "医学", "解剖", "临床", "关节", "生理", "细胞", "工程", "力学", "诊断", "结构", "实验",
        "medical", "anatomy", "clinical", "biomechanics", "engineering", "cell", "diagnostic", "physics",
    ),
    "sports_culture": (
        "体育", "纪录", "爆发", "比赛", "冲刺", "夺冠", "街头", "极限", "速度", "赛季", "竞技",
        "sports", "athletic", "sprint", "record", "championship", "velocity", "stadium", "workout",
    ),
}

_COLOR_TEMP_ADJACENCY: dict[str, set[str]] = {
    "warm_tungsten": {"neutral_studio"},
    "neutral_studio": {"warm_tungsten", "cool_daylight"},
    "cool_daylight": {"neutral_studio"},
    "high_contrast_stage": {"warm_tungsten", "neutral_studio"},
}

_BOOTSTRAP_RECIPES: tuple[dict[str, Any], ...] = (
    {
        "exemplar_id": "seed_nyt_warm_archival_cartography",
        "recipe_name": "NYT Warm Archival Cartography",
        "domain": "humanities",
        "archetype": "spatial_cartography",
        "color_temperature": "warm_tungsten",
        "stage_mode": "split_stage",
        "score": 9.5,
        "art_spec": {
            "design_system_name": "NYT Warm Archival Cartography",
            "mood_rationale": "Warm cotton archival sheet harmonized with tungsten studio lighting and vermilion cartographic routes.",
            "surface_bg_hex": "#F3EFE6",
            "surface_secondary_hex": "#E8E2D5",
            "ink_primary_hex": "#1C1917",
            "ink_muted_hex": "#6B635B",
            "accent_hex": "#C84B31",
            "ocean_or_grid_hex": "#DCE7EB",
            "is_light_surface": True,
            "texture_kind": "archival_cotton_paper",
            "primary_font_family": "'ACEdSerif', 'Songti SC', serif",
            "data_font_family": "'ACDin', 'DIN Condensed', monospace",
            "serif_accent_family": "'ACGeorgia', 'Georgia', serif",
            "layout_grammar": "archival_cartography",
            "motion_easing": "cubic-bezier(0.22, 1, 0.36, 1)",
            "enter_ms": 320,
        },
        "layout_skeleton": {
            "headline_px": 48,
            "data_readout_px": 56,
            "label_px": 22,
            "halo_stroke_px": 7,
            "whitespace_ratio": 0.34,
            "hairline_alpha": 0.22,
        },
    },
    {
        "exemplar_id": "seed_vox_bloomberg_dark_live_specimen",
        "recipe_name": "Vox/Bloomberg Dark Live Specimen",
        "domain": "ai_tech",
        "archetype": "mechanism_specimen",
        "color_temperature": "warm_tungsten",
        "stage_mode": "split_stage",
        "score": 9.4,
        "art_spec": {
            "design_system_name": "Vox/Bloomberg Dark Live Specimen",
            "mood_rationale": "Warm obsidian darkroom surface with 35mm silver grain, terracotta rule highlights, and live rule grid.",
            "surface_bg_hex": "#171513",
            "surface_secondary_hex": "#231F1C",
            "ink_primary_hex": "#F4EFE6",
            "ink_muted_hex": "#A69D90",
            "accent_hex": "#E05A3A",
            "ocean_or_grid_hex": "#2D2824",
            "is_light_surface": False,
            "texture_kind": "35mm_film_grain",
            "primary_font_family": "'ACEdSerif', 'Songti SC', serif",
            "data_font_family": "'ACDin', 'SF Mono', monospace",
            "serif_accent_family": "'ACGeorgia', 'Georgia', serif",
            "layout_grammar": "live_rule_specimen",
            "motion_easing": "cubic-bezier(0.22, 1, 0.36, 1)",
            "enter_ms": 240,
        },
        "layout_skeleton": {
            "headline_px": 50,
            "index_numeral_px": 82,
            "label_px": 22,
            "specimen_grid": "3x3_live_transform",
            "whitespace_ratio": 0.30,
            "hairline_alpha": 0.18,
        },
    },
    {
        "exemplar_id": "seed_ft_architectural_data_journalism",
        "recipe_name": "FT Architectural Data Journalism",
        "domain": "finance_business",
        "archetype": "benchmark_contrast",
        "color_temperature": "neutral_studio",
        "stage_mode": "split_stage",
        "score": 9.4,
        "art_spec": {
            "design_system_name": "FT Architectural Data Journalism",
            "mood_rationale": "Warm newsprint editorial sheet with sharp architectural columns, claret ceiling hatch band, and tabular numerals.",
            "surface_bg_hex": "#F6EBE1",
            "surface_secondary_hex": "#EADBC9",
            "ink_primary_hex": "#1A1817",
            "ink_muted_hex": "#6E645C",
            "accent_hex": "#990F3D",
            "ocean_or_grid_hex": "#DFCBB5",
            "is_light_surface": True,
            "texture_kind": "swiss_hairline_grid",
            "primary_font_family": "'ACEdSerif', 'Songti SC', serif",
            "data_font_family": "'ACDin', 'SF Mono', monospace",
            "serif_accent_family": "'ACGeorgia', 'Georgia', serif",
            "layout_grammar": "architectural_data_journalism",
            "motion_easing": "cubic-bezier(0.20, 0.95, 0.32, 1)",
            "enter_ms": 260,
        },
        "layout_skeleton": {
            "headline_px": 48,
            "hero_stat_px": 64,
            "label_px": 22,
            "ceiling_hatch_deg": 45,
            "baseline_break_zoom": True,
            "whitespace_ratio": 0.32,
        },
    },
    {
        "exemplar_id": "seed_swiss_alabaster_medical_schematic",
        "recipe_name": "Swiss Alabaster Medical/Engineering Schematic",
        "domain": "medical_engineering",
        "archetype": "structural_flow",
        "color_temperature": "cool_daylight",
        "stage_mode": "split_stage",
        "score": 9.3,
        "art_spec": {
            "design_system_name": "Swiss Alabaster Medical/Engineering Schematic",
            "mood_rationale": "Cool daylight alabaster blueprint with precision cross-tick grid, Klein cobalt force vectors, and tabular annotations.",
            "surface_bg_hex": "#F5F7F8",
            "surface_secondary_hex": "#E7ECF0",
            "ink_primary_hex": "#14181D",
            "ink_muted_hex": "#5C6672",
            "accent_hex": "#1D4ED8",
            "ocean_or_grid_hex": "#D6DFE8",
            "is_light_surface": True,
            "texture_kind": "technical_cross_tick",
            "primary_font_family": "'ACNoto', 'PingFang SC', sans-serif",
            "data_font_family": "'ACDin', 'SF Mono', monospace",
            "serif_accent_family": "'ACGeorgia', 'Georgia', serif",
            "layout_grammar": "unboxed_editorial_grid",
            "motion_easing": "cubic-bezier(0.18, 0.90, 0.30, 1)",
            "enter_ms": 220,
        },
        "layout_skeleton": {
            "headline_px": 46,
            "step_numeral_px": 52,
            "label_px": 21,
            "vector_arrow_stroke_px": 2.5,
            "whitespace_ratio": 0.36,
        },
    },
    {
        "exemplar_id": "seed_high_tension_amber_sports_poster",
        "recipe_name": "High-Tension Amber Sports Poster",
        "domain": "sports_culture",
        "archetype": "scale_shift",
        "color_temperature": "high_contrast_stage",
        "stage_mode": "in_frame_callout",
        "score": 9.3,
        "art_spec": {
            "design_system_name": "High-Tension Amber Sports Poster",
            "mood_rationale": "High-contrast stage carbon backdrop with oversized condensed numerals, amber gold diagonal rule, and snappy spring timing.",
            "surface_bg_hex": "#161412",
            "surface_secondary_hex": "#24201B",
            "ink_primary_hex": "#FAF6EE",
            "ink_muted_hex": "#B5ABA0",
            "accent_hex": "#D97706",
            "ocean_or_grid_hex": "#332C24",
            "is_light_surface": False,
            "texture_kind": "35mm_film_grain",
            "primary_font_family": "'ACNoto', 'PingFang SC', sans-serif",
            "data_font_family": "'ACDin', 'DIN Condensed', sans-serif",
            "serif_accent_family": "'ACGeorgia', 'Georgia', serif",
            "layout_grammar": "high_tension_poster_callout",
            "motion_easing": "cubic-bezier(0.16, 1, 0.30, 1)",
            "enter_ms": 180,
        },
        "layout_skeleton": {
            "headline_px": 38,
            "poster_numeral_px": 76,
            "label_px": 20,
            "whitespace_ratio": 0.28,
        },
    },
)


def resolve_memory_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve `<AUTOCLIP_DATA_DIR>/automotion_memory.sqlite` dynamically for strict test isolation."""
    if db_path is not None:
        p = Path(db_path).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return (get_data_directory() / MEMORY_DB_FILENAME).resolve()


def infer_domain_from_text(text: str) -> str:
    """Deterministically infer editorial domain tag from transcript summary or headline."""
    lowered = (text or "").lower()
    if not lowered.strip():
        return "general"
    best_domain = "general"
    best_hits = 0
    for dom, keywords in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in lowered)
        if hits > best_hits:
            best_hits = hits
            best_domain = dom
    return best_domain


def anonymize_design_rationale(text: str) -> str:
    """Strip clip-specific quotes, paths, URLs, and concrete metrics before persisting recipe tokens."""
    cleaned = str(text or "")
    cleaned = re.sub(r"https?://\S+", "[url]", cleaned)
    cleaned = re.sub(r"/(?:Users|home|tmp|var)/\S+", "[path]", cleaned)
    cleaned = re.sub(r"[“\"'「『][^”\"'」』]{1,48}[”\"'」』]", "[quote]", cleaned)
    cleaned = re.sub(r"\b\d+(?:\.\d+)?%?\b", "[metric]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:240] or "Anonymized high-craft editorial design system recipe."


class ExemplarBank:
    """SQLite-backed positive evolution bank storing `>= 9.2/10`, `0`-repair editorial design recipes."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._explicit_db_path = Path(db_path).expanduser().resolve() if db_path is not None else None
        self._init_schema_and_seed()

    @property
    def db_path(self) -> Path:
        return resolve_memory_db_path(self._explicit_db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema_and_seed(self) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS exemplar_recipes (
                    exemplar_id TEXT PRIMARY KEY,
                    recipe_name TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    archetype TEXT NOT NULL,
                    color_temperature TEXT NOT NULL,
                    stage_mode TEXT NOT NULL,
                    score REAL NOT NULL,
                    repair_rounds INTEGER NOT NULL DEFAULT 0,
                    zero_touch_exports INTEGER NOT NULL DEFAULT 0,
                    toggle_offs INTEGER NOT NULL DEFAULT 0,
                    rerolls INTEGER NOT NULL DEFAULT 0,
                    weight_boost REAL NOT NULL DEFAULT 1.0,
                    art_spec_json TEXT NOT NULL,
                    layout_skeleton_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_exemplar_lookup
                ON exemplar_recipes (domain, archetype, color_temperature, stage_mode);
                """
            )
            for seed in _BOOTSTRAP_RECIPES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO exemplar_recipes (
                        exemplar_id, recipe_name, domain, archetype, color_temperature, stage_mode,
                        score, repair_rounds, zero_touch_exports, toggle_offs, rerolls, weight_boost,
                        art_spec_json, layout_skeleton_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, 0, 0, 1.0, ?, ?, ?);
                    """,
                    (
                        seed["exemplar_id"],
                        seed["recipe_name"],
                        seed["domain"],
                        seed["archetype"],
                        seed["color_temperature"],
                        seed["stage_mode"],
                        float(seed["score"]),
                        json.dumps(seed["art_spec"], ensure_ascii=False, sort_keys=True),
                        json.dumps(seed["layout_skeleton"], ensure_ascii=False, sort_keys=True),
                        now,
                    ),
                )
            conn.commit()

    def count(self) -> int:
        self._init_schema_and_seed()
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM exemplar_recipes;").fetchone()
            return int(row["cnt"]) if row else 0

    def list_exemplars(self) -> list[dict[str, Any]]:
        self._init_schema_and_seed()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM exemplar_recipes ORDER BY score * weight_boost DESC, created_at DESC;"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "exemplar_id": str(row["exemplar_id"]),
            "recipe_name": str(row["recipe_name"]),
            "domain": str(row["domain"]),
            "archetype": str(row["archetype"]),
            "color_temperature": str(row["color_temperature"]),
            "stage_mode": str(row["stage_mode"]),
            "score": float(row["score"]),
            "repair_rounds": int(row["repair_rounds"]),
            "zero_touch_exports": int(row["zero_touch_exports"]),
            "toggle_offs": int(row["toggle_offs"]),
            "rerolls": int(row["rerolls"]),
            "weight_boost": float(row["weight_boost"]),
            "art_direction": json.loads(row["art_spec_json"]),
            "layout_skeleton": json.loads(row["layout_skeleton_json"]),
            "created_at": str(row["created_at"]),
        }

    def retrieve_inspirations(
        self,
        *,
        domain: str | None = None,
        archetype: str | None = None,
        color_temperature: str | None = None,
        stage_mode: str | None = None,
        cognitive_plan: CognitivePlan | None = None,
        footage_profile: FootageProfile | None = None,
        top_k: int = 2,
    ) -> list[dict[str, Any]]:
        """Retrieve top-K Style-RAG design recipes matching `(domain, archetype, color_temperature, stage_mode)`."""
        self._init_schema_and_seed()
        resolved_temp = color_temperature or (
            footage_profile.color_temperature if footage_profile is not None else None
        )
        primary_cue = (
            cognitive_plan.cues[0]
            if (cognitive_plan is not None and cognitive_plan.cues)
            else None
        )
        resolved_arch = archetype or (primary_cue.archetype if primary_cue is not None else None)
        resolved_mode = stage_mode or (primary_cue.stage_mode if primary_cue is not None else None)

        if domain:
            resolved_domain = domain
        elif cognitive_plan is not None:
            probe_txt = " ".join(
                [cognitive_plan.clip_summary]
                + [f"{c.headline} {c.thesis_delta_i}" for c in cognitive_plan.cues]
            )
            resolved_domain = infer_domain_from_text(probe_txt)
        else:
            resolved_domain = "general"

        candidates = self.list_exemplars()
        scored: list[tuple[float, dict[str, Any]]] = []
        for item in candidates:
            sim = 0.0
            if resolved_temp:
                if item["color_temperature"] == resolved_temp:
                    sim += 0.35
                elif item["color_temperature"] in _COLOR_TEMP_ADJACENCY.get(resolved_temp, set()):
                    sim += 0.15
            else:
                sim += 0.18

            if resolved_arch:
                if item["archetype"] == resolved_arch:
                    sim += 0.30
            else:
                sim += 0.15

            if resolved_domain and resolved_domain != "general":
                if item["domain"] == resolved_domain:
                    sim += 0.20
            else:
                sim += 0.10

            if resolved_mode:
                if item["stage_mode"] == resolved_mode:
                    sim += 0.15
            else:
                sim += 0.08

            quality_factor = (float(item["score"]) / 10.0) * max(0.35, min(1.5, float(item["weight_boost"])))
            rank_score = round(sim * quality_factor, 4)
            enriched = dict(item)
            enriched["similarity"] = round(sim, 4)
            enriched["rank_score"] = rank_score
            scored.append((rank_score, enriched))

        scored.sort(key=lambda pair: (pair[0], pair[1]["score"]), reverse=True)
        return [entry for _, entry in scored[: max(1, int(top_k))]]

    def ingest(
        self,
        *,
        art_direction: ArtDirectionSpec | dict[str, Any],
        cue: CognitiveCue | None = None,
        cognitive_plan: CognitivePlan | None = None,
        footage_profile: FootageProfile | None = None,
        diagnostic: DiagnosticPatchSpec | None = None,
        total_score: float | None = None,
        repair_rounds: int | None = None,
        domain: str | None = None,
        archetype: str | None = None,
        color_temperature: str | None = None,
        stage_mode: str | None = None,
        layout_skeleton: dict[str, Any] | None = None,
        zero_touch_export: bool = False,
    ) -> str | None:
        """Distill and store an anonymized recipe iff `score >= 9.2` and `repair_rounds == 0`."""
        self._init_schema_and_seed()

        effective_score = (
            float(total_score)
            if total_score is not None
            else (float(diagnostic.total_score) if diagnostic is not None else 0.0)
        )
        effective_rounds = (
            int(repair_rounds)
            if repair_rounds is not None
            else (int(diagnostic.round_index) if diagnostic is not None else 0)
        )
        is_approved = True if diagnostic is None else bool(diagnostic.approved)

        if not is_approved or effective_rounds > 0 or effective_score < MIN_EXEMPLAR_SCORE:
            return None

        raw_spec = (
            art_direction.model_dump()
            if hasattr(art_direction, "model_dump")
            else dict(art_direction)
        )
        anon_spec = dict(raw_spec)
        anon_spec["mood_rationale"] = anonymize_design_rationale(str(raw_spec.get("mood_rationale", "")))
        anon_spec["design_system_name"] = anonymize_design_rationale(
            str(raw_spec.get("design_system_name", "Distilled Editorial System"))
        )[:80]

        resolved_arch = archetype or (cue.archetype if cue is not None else "benchmark_contrast")
        resolved_mode = stage_mode or (cue.stage_mode if cue is not None else "split_stage")
        resolved_temp = color_temperature or (
            footage_profile.color_temperature if footage_profile is not None else "neutral_studio"
        )
        if domain:
            resolved_domain = domain
        elif cognitive_plan is not None:
            resolved_domain = infer_domain_from_text(
                f"{cognitive_plan.clip_summary} {cue.headline if cue is not None else ''}"
            )
        elif cue is not None:
            resolved_domain = infer_domain_from_text(f"{cue.headline} {cue.thesis_delta_i}")
        else:
            resolved_domain = "general"

        skeleton = dict(layout_skeleton or {})
        skeleton.setdefault("layout_grammar", anon_spec.get("layout_grammar", "unboxed_editorial_grid"))
        skeleton.setdefault("texture_kind", anon_spec.get("texture_kind", "35mm_film_grain"))
        skeleton.setdefault("is_light_surface", bool(anon_spec.get("is_light_surface", False)))
        skeleton.setdefault("enter_ms", int(anon_spec.get("enter_ms", 240)))

        fingerprint_src = json.dumps(
            {
                "domain": resolved_domain,
                "archetype": resolved_arch,
                "color_temperature": resolved_temp,
                "stage_mode": resolved_mode,
                "surface_bg_hex": str(anon_spec.get("surface_bg_hex", "")).upper(),
                "accent_hex": str(anon_spec.get("accent_hex", "")).upper(),
                "layout_grammar": anon_spec.get("layout_grammar", ""),
            },
            sort_keys=True,
        )
        digest = hashlib.sha256(fingerprint_src.encode("utf-8")).hexdigest()[:14]
        exemplar_id = f"distilled_{resolved_domain}_{digest}"
        now = datetime.now(UTC).isoformat()
        zt_inc = 1 if zero_touch_export else 0
        boost = 1.08 if zero_touch_export else 1.0

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT score, zero_touch_exports, weight_boost FROM exemplar_recipes WHERE exemplar_id = ?;",
                (exemplar_id,),
            ).fetchone()
            if existing:
                new_score = max(float(existing["score"]), round(effective_score, 3))
                new_zt = int(existing["zero_touch_exports"]) + zt_inc
                new_boost = min(1.5, float(existing["weight_boost"]) + (0.06 if zero_touch_export else 0.02))
                conn.execute(
                    """
                    UPDATE exemplar_recipes
                    SET score = ?, zero_touch_exports = ?, weight_boost = ?,
                        art_spec_json = ?, layout_skeleton_json = ?
                    WHERE exemplar_id = ?;
                    """,
                    (
                        new_score,
                        new_zt,
                        round(new_boost, 4),
                        json.dumps(anon_spec, ensure_ascii=False, sort_keys=True),
                        json.dumps(skeleton, ensure_ascii=False, sort_keys=True),
                        exemplar_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO exemplar_recipes (
                        exemplar_id, recipe_name, domain, archetype, color_temperature, stage_mode,
                        score, repair_rounds, zero_touch_exports, toggle_offs, rerolls, weight_boost,
                        art_spec_json, layout_skeleton_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 0, ?, ?, ?, ?);
                    """,
                    (
                        exemplar_id,
                        anon_spec["design_system_name"],
                        resolved_domain,
                        resolved_arch,
                        resolved_temp,
                        resolved_mode,
                        round(effective_score, 3),
                        zt_inc,
                        round(boost, 4),
                        json.dumps(anon_spec, ensure_ascii=False, sort_keys=True),
                        json.dumps(skeleton, ensure_ascii=False, sort_keys=True),
                        now,
                    ),
                )
            conn.commit()
        return exemplar_id
