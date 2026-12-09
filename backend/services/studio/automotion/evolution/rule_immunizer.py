"""Middle-Loop Negative ("3-Strikes Auto-Immunization") & Outer-Loop Product Signal Engine."""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from backend.services.studio.automotion.evolution.exemplar_bank import (
    resolve_memory_db_path,
)

PROMOTION_STRIKE_THRESHOLD = 3
ProductSignalKind = Literal[
    "zero_touch_export",
    "card_toggle_off",
    "style_reroll",
    "inline_text_edit",
]


def compute_compact_patch_diff(before_html: str, after_html: str, *, max_lines: int = 24) -> str:
    """Compute a concise unified diff between pre-repair and post-repair Code-as-IR HTML."""
    a_lines = (before_html or "").splitlines()
    b_lines = (after_html or "").splitlines()
    diff_lines = list(
        difflib.unified_diff(a_lines, b_lines, fromfile="before", tofile="after", lineterm="", n=1)
    )
    if not diff_lines:
        return ""
    return "\n".join(diff_lines[:max_lines])


def normalize_pattern_signature(
    violation_code: str,
    *,
    pattern_signature: str = "",
    selector: str = "",
    bad_token: str = "",
) -> str:
    """Canonicalize recurring defect features across distinct clips into a stable clustering key."""
    if pattern_signature.strip():
        return pattern_signature.strip()
    code_part = re.sub(r"[^A-Za-z0-9_:-]", "_", (violation_code or "UNKNOWN").upper())
    if bad_token.strip():
        tok = bad_token.strip()[:64]
        return f"{code_part}::TOKEN::{tok}"
    sel = re.sub(r"\d+", "*", (selector or "global").strip().lower())[:64]
    return f"{code_part}::SEL::{sel}"


class RuleImmunizer:
    """Clusters inner-loop repairs in SQLite and auto-promotes `count >= 3` patterns into Tier-1/2 guards."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        strike_threshold: int = PROMOTION_STRIKE_THRESHOLD,
    ) -> None:
        self._explicit_db_path = Path(db_path).expanduser().resolve() if db_path is not None else None
        self.strike_threshold = max(1, int(strike_threshold))
        self._init_schema()

    @property
    def db_path(self) -> Path:
        return resolve_memory_db_path(self._explicit_db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS repair_incidents (
                    incident_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cue_id TEXT NOT NULL,
                    violation_code TEXT NOT NULL,
                    target_tier TEXT NOT NULL,
                    pattern_signature TEXT NOT NULL,
                    selector TEXT NOT NULL DEFAULT '',
                    patch_diff TEXT NOT NULL DEFAULT '',
                    check_payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_repair_signature
                ON repair_incidents (violation_code, pattern_signature);
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS immunized_rules (
                    rule_id TEXT PRIMARY KEY,
                    violation_code TEXT NOT NULL,
                    pattern_signature TEXT NOT NULL UNIQUE,
                    target_tier TEXT NOT NULL,
                    check_kind TEXT NOT NULL,
                    check_payload_json TEXT NOT NULL,
                    deterministic_hint TEXT NOT NULL,
                    hit_count INTEGER NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    regression_case_json TEXT NOT NULL,
                    promoted_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS product_signals (
                    signal_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_kind TEXT NOT NULL,
                    clip_id TEXT NOT NULL DEFAULT '',
                    cue_id TEXT NOT NULL DEFAULT '',
                    exemplar_id TEXT NOT NULL DEFAULT '',
                    domain TEXT NOT NULL DEFAULT 'general',
                    archetype TEXT NOT NULL DEFAULT 'all',
                    color_temperature TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS adaptive_thresholds (
                    scope_key TEXT PRIMARY KEY,
                    delta_i_min_confidence REAL NOT NULL DEFAULT 0.68,
                    headline_char_budget_delta INTEGER NOT NULL DEFAULT 0,
                    max_cues_per_minute REAL NOT NULL DEFAULT 2.5,
                    updated_at TEXT NOT NULL
                );
                """
            )
            conn.commit()

    @staticmethod
    def _derive_guard_spec(
        *,
        violation_code: str,
        pattern_signature: str,
        patch_diff: str,
        target_tier: str,
        selector: str,
        explicit_payload: dict[str, Any] | None,
    ) -> tuple[str, str, dict[str, Any], str]:
        """Derive `(resolved_tier, check_kind, check_payload, deterministic_hint)` for an immunized rule."""
        payload = dict(explicit_payload or {})
        hint = str(payload.pop("deterministic_hint", "") or "").strip()

        if "check_kind" in payload:
            kind = str(payload.pop("check_kind"))
            tier = target_tier or ("tier1_ast" if kind in {"regex_ban", "literal_ban", "css_token_ban"} else "tier2_dom")
            if not hint:
                hint = f"Immunized guard ({violation_code}): eliminate pattern '{pattern_signature}'."
            return tier, kind, payload, hint

        if "regex" in payload:
            if not hint:
                hint = f"Immunized Tier-1 regex ban ({violation_code}): remove matching construct."
            return "tier1_ast", "regex_ban", payload, hint

        if "banned_token" in payload:
            if not hint:
                hint = f"Immunized Tier-1 token ban ({violation_code}): remove '{payload['banned_token']}'."
            return "tier1_ast", "literal_ban", payload, hint

        if any(k in payload for k in ("min_font_px", "min_halo_px", "safe_margin_px", "min_contrast")):
            if "min_font_px" in payload:
                kind = "min_font_px"
            elif "min_halo_px" in payload:
                kind = "min_halo_px"
            elif "min_contrast" in payload:
                kind = "contrast_floor"
            else:
                kind = "safe_margin_px"
            payload.setdefault("selector", selector or "*")
            if not hint:
                hint = f"Immunized Tier-2 geometry rule ({violation_code}) on '{payload['selector']}'."
            return "tier2_dom", kind, payload, hint

        # Parse structured pattern_signature prefixes: e.g. "REGEX::...", "TOKEN::...", "MIN_HALO::7"
        if "::REGEX::" in pattern_signature:
            rx = pattern_signature.split("::REGEX::", 1)[1]
            return (
                "tier1_ast",
                "regex_ban",
                {"regex": rx},
                hint or f"Auto-immunized regex ban for {violation_code}: avoid /{rx}/.",
            )
        if "::TOKEN::" in pattern_signature:
            tok = pattern_signature.split("::TOKEN::", 1)[1]
            return (
                "tier1_ast",
                "literal_ban",
                {"banned_token": tok},
                hint or f"Auto-immunized literal ban for {violation_code}: remove '{tok}'.",
            )

        # Extract removed bad line from unified patch_diff if available
        for raw_line in (patch_diff or "").splitlines():
            if raw_line.startswith("-") and not raw_line.startswith("---"):
                candidate = raw_line[1:].strip()
                if 4 <= len(candidate) <= 120:
                    return (
                        "tier1_ast",
                        "literal_ban",
                        {"banned_token": candidate},
                        hint or f"Auto-immunized from 3x recurring repair diff ({violation_code}): avoid `{candidate}`.",
                    )

        resolved_tier = target_tier if target_tier in {"tier1_ast", "tier2_dom"} else "tier1_ast"
        if resolved_tier == "tier2_dom":
            return (
                "tier2_dom",
                "safe_margin_px",
                {"selector": selector or "*", "safe_margin_px": 8.0},
                hint or f"Auto-immunized Tier-2 margin guard ({violation_code}) on `{selector or '*'}`.",
            )
        return (
            "tier1_ast",
            "literal_ban",
            {"banned_token": pattern_signature},
            hint or f"Auto-immunized Tier-1 signature ban ({violation_code}).",
        )

    def record(
        self,
        *,
        violation_code: str,
        pattern_signature: str = "",
        patch_diff: str = "",
        cue_id: str = "cue_unknown",
        target_tier: Literal["tier1_ast", "tier2_dom"] = "tier1_ast",
        selector: str = "",
        bad_token: str = "",
        check_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a repair incident; when `(violation_code, pattern_signature)` hits `>= 3`, auto-promote rule."""
        self._init_schema()
        sig = normalize_pattern_signature(
            violation_code,
            pattern_signature=pattern_signature,
            selector=selector,
            bad_token=bad_token,
        )
        now = datetime.now(UTC).isoformat()
        payload_json = json.dumps(check_payload or {}, ensure_ascii=False, sort_keys=True)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO repair_incidents (
                    cue_id, violation_code, target_tier, pattern_signature,
                    selector, patch_diff, check_payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (cue_id, violation_code, target_tier, sig, selector, patch_diff, payload_json, now),
            )
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM repair_incidents
                WHERE violation_code = ? AND pattern_signature = ?;
                """,
                (violation_code, sig),
            ).fetchone()
            hit_count = int(row["cnt"]) if row else 1

            promoted = False
            rule_id = ""
            if hit_count >= self.strike_threshold:
                resolved_tier, check_kind, derived_payload, hint = self._derive_guard_spec(
                    violation_code=violation_code,
                    pattern_signature=sig,
                    patch_diff=patch_diff,
                    target_tier=target_tier,
                    selector=selector,
                    explicit_payload=check_payload,
                )
                digest = hashlib.sha256(f"{violation_code}::{sig}".encode("utf-8")).hexdigest()[:12]
                rule_id = f"imm_{violation_code.lower()}_{digest}"
                regression_case = {
                    "rule_id": rule_id,
                    "expected_violation_code": f"IMMUNIZED_{violation_code.upper()}",
                    "pattern_signature": sig,
                    "target_tier": resolved_tier,
                    "check_kind": check_kind,
                    "sample_patch_diff": patch_diff[:400],
                }
                conn.execute(
                    """
                    INSERT INTO immunized_rules (
                        rule_id, violation_code, pattern_signature, target_tier, check_kind,
                        check_payload_json, deterministic_hint, hit_count, active,
                        regression_case_json, promoted_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    ON CONFLICT(pattern_signature) DO UPDATE SET
                        hit_count = excluded.hit_count,
                        active = 1,
                        check_payload_json = excluded.check_payload_json,
                        deterministic_hint = excluded.deterministic_hint;
                    """,
                    (
                        rule_id,
                        violation_code,
                        sig,
                        resolved_tier,
                        check_kind,
                        json.dumps(derived_payload, ensure_ascii=False, sort_keys=True),
                        hint,
                        hit_count,
                        json.dumps(regression_case, ensure_ascii=False, sort_keys=True),
                        now,
                    ),
                )
                promoted = True
            conn.commit()

        return {
            "violation_code": violation_code,
            "pattern_signature": sig,
            "hit_count": hit_count,
            "promoted": promoted,
            "rule_id": rule_id,
        }

    def get_active_rules(self, tier: Literal["tier1_ast", "tier2_dom"] | None = None) -> list[dict[str, Any]]:
        """Return all active auto-promoted deterministic rules (optionally filtered by tier)."""
        self._init_schema()
        with self._connect() as conn:
            if tier:
                rows = conn.execute(
                    "SELECT * FROM immunized_rules WHERE active = 1 AND target_tier = ? ORDER BY hit_count DESC;",
                    (tier,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM immunized_rules WHERE active = 1 ORDER BY hit_count DESC;"
                ).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            results.append(
                {
                    "rule_id": str(r["rule_id"]),
                    "violation_code": str(r["violation_code"]),
                    "pattern_signature": str(r["pattern_signature"]),
                    "target_tier": str(r["target_tier"]),
                    "check_kind": str(r["check_kind"]),
                    "check_payload": json.loads(r["check_payload_json"]),
                    "deterministic_hint": str(r["deterministic_hint"]),
                    "hit_count": int(r["hit_count"]),
                    "regression_case": json.loads(r["regression_case_json"]),
                    "promoted_at": str(r["promoted_at"]),
                }
            )
        return results

    def record_product_signal(
        self,
        signal_kind: ProductSignalKind,
        *,
        clip_id: str = "",
        cue_id: str = "",
        exemplar_id: str = "",
        rejected_exemplar_id: str = "",
        kept_exemplar_id: str = "",
        domain: str = "general",
        archetype: str = "all",
        color_temperature: str = "",
        edited_before: str = "",
        edited_after: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record outer-loop implicit product signals and update exemplar weights & cognitive thresholds."""
        self._init_schema()
        now = datetime.now(UTC).isoformat()
        scope_key = f"{domain or 'general'}::{archetype or 'all'}"
        payload = dict(extra or {})
        if rejected_exemplar_id:
            payload["rejected_exemplar_id"] = rejected_exemplar_id
        if kept_exemplar_id:
            payload["kept_exemplar_id"] = kept_exemplar_id
        if edited_before or edited_after:
            payload["edit_len_delta"] = len(edited_after) - len(edited_before)

        with self._connect() as conn:
            # Ensure exemplar_recipes table exists if product signal arrives before ExemplarBank init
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
                INSERT INTO product_signals (
                    signal_kind, clip_id, cue_id, exemplar_id, domain, archetype,
                    color_temperature, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    signal_kind,
                    clip_id,
                    cue_id,
                    exemplar_id or kept_exemplar_id,
                    domain or "general",
                    archetype or "all",
                    color_temperature,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )

            cur_th = conn.execute(
                "SELECT * FROM adaptive_thresholds WHERE scope_key = ?;",
                (scope_key,),
            ).fetchone()
            delta_i_conf = float(cur_th["delta_i_min_confidence"]) if cur_th else 0.68
            char_delta = int(cur_th["headline_char_budget_delta"]) if cur_th else 0
            cues_per_min = float(cur_th["max_cues_per_minute"]) if cur_th else 2.5

            if signal_kind == "zero_touch_export":
                delta_i_conf = max(0.55, round(delta_i_conf - 0.01, 4))
                target_ex = exemplar_id or kept_exemplar_id
                if target_ex:
                    conn.execute(
                        """
                        UPDATE exemplar_recipes
                        SET zero_touch_exports = zero_touch_exports + 1,
                            weight_boost = MIN(1.5, weight_boost + 0.08)
                        WHERE exemplar_id = ?;
                        """,
                        (target_ex,),
                    )
            elif signal_kind == "card_toggle_off":
                delta_i_conf = min(0.92, round(delta_i_conf + 0.04, 4))
                cues_per_min = max(1.0, round(cues_per_min - 0.15, 3))
                if exemplar_id:
                    conn.execute(
                        """
                        UPDATE exemplar_recipes
                        SET toggle_offs = toggle_offs + 1,
                            weight_boost = MAX(0.35, weight_boost - 0.06)
                        WHERE exemplar_id = ?;
                        """,
                        (exemplar_id,),
                    )
            elif signal_kind == "style_reroll":
                rej_id = rejected_exemplar_id or exemplar_id
                if rej_id:
                    conn.execute(
                        """
                        UPDATE exemplar_recipes
                        SET rerolls = rerolls + 1,
                            weight_boost = MAX(0.35, weight_boost - 0.10)
                        WHERE exemplar_id = ?;
                        """,
                        (rej_id,),
                    )
                if kept_exemplar_id:
                    conn.execute(
                        """
                        UPDATE exemplar_recipes
                        SET weight_boost = MIN(1.5, weight_boost + 0.08)
                        WHERE exemplar_id = ?;
                        """,
                        (kept_exemplar_id,),
                    )
            elif signal_kind == "inline_text_edit":
                if edited_before and edited_after and len(edited_after) < len(edited_before):
                    char_delta = max(-6, char_delta - 1)
                elif edited_before and edited_after and len(edited_after) > len(edited_before):
                    char_delta = min(4, char_delta + 1)

            conn.execute(
                """
                INSERT INTO adaptive_thresholds (
                    scope_key, delta_i_min_confidence, headline_char_budget_delta,
                    max_cues_per_minute, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(scope_key) DO UPDATE SET
                    delta_i_min_confidence = excluded.delta_i_min_confidence,
                    headline_char_budget_delta = excluded.headline_char_budget_delta,
                    max_cues_per_minute = excluded.max_cues_per_minute,
                    updated_at = excluded.updated_at;
                """,
                (scope_key, delta_i_conf, char_delta, cues_per_min, now),
            )
            conn.commit()

        return {
            "scope_key": scope_key,
            "signal_kind": signal_kind,
            "delta_i_min_confidence": delta_i_conf,
            "headline_char_budget_delta": char_delta,
            "max_cues_per_minute": cues_per_min,
        }

    def get_adaptive_thresholds(self, *, domain: str = "general", archetype: str = "all") -> dict[str, Any]:
        """Read current outer-loop calibrated thresholds for `(domain, archetype)`."""
        self._init_schema()
        scope_key = f"{domain or 'general'}::{archetype or 'all'}"
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM adaptive_thresholds WHERE scope_key = ?;",
                (scope_key,),
            ).fetchone()
            if row is None and archetype != "all":
                row = conn.execute(
                    "SELECT * FROM adaptive_thresholds WHERE scope_key = ?;",
                    (f"{domain or 'general'}::all",),
                ).fetchone()
        if row is None:
            return {
                "scope_key": scope_key,
                "delta_i_min_confidence": 0.68,
                "headline_char_budget_delta": 0,
                "max_cues_per_minute": 2.5,
            }
        return {
            "scope_key": str(row["scope_key"]),
            "delta_i_min_confidence": float(row["delta_i_min_confidence"]),
            "headline_char_budget_delta": int(row["headline_char_budget_delta"]),
            "max_cues_per_minute": float(row["max_cues_per_minute"]),
        }
