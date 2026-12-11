"""Shared editorial planning, typesetting and verification for publishing covers
(Facade; implementation split into cover_brief_parts/).
"""
from __future__ import annotations

import logging
import os

from backend.services.cover_brief_parts.execution import (
    Rejected,
    _repair_prompt,
    atomic,
    begin,
    commit,
    fingerprint,
    make,
    record,
    record_rejection,
    save,
    stored_path,
)
from backend.services.cover_brief_parts.planning import (
    CoverBrief,
    Mode,
    Options,
    Recipe,
    choose_copy,
    compat_prompt,
    compile_prompt,
    join_lines,
    matches,
    norm,
    plan,
    selected_candidate,
)
from backend.services.cover_brief_parts.typesetting import (
    _font,
    _measure,
    _missing_glyphs,
    _resolve_cover_font_path,
    _wrap,
    fit_model,
    render,
    typeface,
)
from backend.services.studio import cover_design as cd

logger = logging.getLogger(__name__)

VERSION = "brief-7"

__all__ = [
    "CoverBrief",
    "Mode",
    "Options",
    "Recipe",
    "Rejected",
    "VERSION",
    "_font",
    "_measure",
    "_missing_glyphs",
    "_repair_prompt",
    "_resolve_cover_font_path",
    "_wrap",
    "atomic",
    "begin",
    "cd",
    "choose_copy",
    "commit",
    "compat_prompt",
    "compile_prompt",
    "fingerprint",
    "fit_model",
    "join_lines",
    "make",
    "matches",
    "norm",
    "os",
    "plan",
    "record",
    "record_rejection",
    "render",
    "save",
    "selected_candidate",
    "stored_path",
    "typeface",
]
