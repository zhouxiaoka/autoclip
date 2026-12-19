"""Unified Packaging Plan Arbiter (PR C1 — AI Visual Director foundation).

Eliminates hard-stacked conflicts between:
  1. HTML Packaging Templates (``editorial``, ``street``, dynamic catalog styles)
  2. Motion Spec v3 (``motion_pipeline.enhance_rendered_clip``)
  3. AutoMotion post-packaging (``apply_automotion_post_packaging``)

Core invariants enforced on every clip:
  - Single caption owner (``html_template | automotion | classic_burn``) — never double-burn captions.
  - Single motion channel (``none | motion_v3 | automotion``) — never stack two motion engines
    or trigger redundant triple re-encodes.
  - 100% backwards-compatible with all existing ``template.yaml`` files and ``v1.7.9`` classic flows.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

CaptionOwner = Literal['html_template', 'automotion', 'classic_burn']
MotionChannel = Literal['none', 'motion_v3', 'automotion']
MotionPolicy = Literal['self_contained', 'allow_motion_v3', 'allow_automotion']

AUTOMOTION_ASPECTS = frozenset({'portrait', 'landscape', 'original'})
VALID_MOTION_POLICIES = frozenset({'self_contained', 'allow_motion_v3', 'allow_automotion'})


@dataclass(frozen=True)
class PackagingPlan:
    """Arbitrated single-source-of-truth render plan for one clip export."""

    caption_owner: CaptionOwner
    motion_channel: MotionChannel
    needs_reencode: bool
    burn_classic_subtitles: bool
    burn_automotion_captions: bool
    allow_motion_v3: bool
    allow_automotion: bool
    template_id: str | None = None
    motion_policy: MotionPolicy = 'self_contained'
    reason: str = ''

    def to_dict(self) -> dict[str, Any]:
        return {
            'caption_owner': self.caption_owner,
            'motion_channel': self.motion_channel,
            'needs_reencode': self.needs_reencode,
            'burn_classic_subtitles': self.burn_classic_subtitles,
            'burn_automotion_captions': self.burn_automotion_captions,
            'allow_motion_v3': self.allow_motion_v3,
            'allow_automotion': self.allow_automotion,
            'template_id': self.template_id,
            'motion_policy': self.motion_policy,
            'reason': self.reason,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PackagingPlan:
        policy = str(raw.get('motion_policy') or 'self_contained')
        if policy not in VALID_MOTION_POLICIES:
            policy = 'self_contained'
        return cls(
            caption_owner=raw['caption_owner'],
            motion_channel=raw['motion_channel'],
            needs_reencode=bool(raw['needs_reencode']),
            burn_classic_subtitles=bool(raw['burn_classic_subtitles']),
            burn_automotion_captions=bool(raw['burn_automotion_captions']),
            allow_motion_v3=bool(raw['allow_motion_v3']),
            allow_automotion=bool(raw['allow_automotion']),
            template_id=raw.get('template_id'),
            motion_policy=policy,  # type: ignore[arg-type]
            reason=str(raw.get('reason') or ''),
        )


class PackagingPlanResolver:
    """Single deterministic arbiter deciding caption ownership & motion channel."""

    @staticmethod
    def resolve(
        *,
        html_template: str | None = None,
        overlay_active: bool = False,
        aspect: str | None = 'portrait',
        subtitles_enabled: bool = True,
        motion_v3_enabled: bool = False,
        automotion_enabled: bool = False,
        degraded_plain_render: bool = False,
        template_motion_policy: str | None = None,
    ) -> PackagingPlan:
        norm_tpl = (html_template or '').strip() or None
        is_html_active = bool(norm_tpl and norm_tpl != 'classic' and overlay_active)
        norm_aspect = (aspect or 'portrait').strip().lower()
        policy: MotionPolicy = (
            template_motion_policy  # type: ignore[assignment]
            if template_motion_policy in VALID_MOTION_POLICIES
            else 'self_contained'
        )
        subs = bool(subtitles_enabled)

        # 0. Plain fallback render: never attach motion overlays or re-encode.
        if degraded_plain_render:
            return PackagingPlan(
                caption_owner='classic_burn',
                motion_channel='none',
                needs_reencode=False,
                burn_classic_subtitles=subs,
                burn_automotion_captions=False,
                allow_motion_v3=False,
                allow_automotion=False,
                template_id=norm_tpl,
                motion_policy=policy,
                reason='degraded_plain_render',
            )

        # 1. Active HTML template owns captions and visual packaging.
        if is_html_active:
            if policy == 'allow_automotion' and automotion_enabled and norm_aspect in AUTOMOTION_ASPECTS:
                return PackagingPlan(
                    caption_owner='html_template',
                    motion_channel='automotion',
                    needs_reencode=True,
                    burn_classic_subtitles=False,
                    burn_automotion_captions=False,
                    allow_motion_v3=False,
                    allow_automotion=True,
                    template_id=norm_tpl,
                    motion_policy=policy,
                    reason='html_template_with_opt_in_automotion',
                )
            if policy == 'allow_motion_v3' and motion_v3_enabled and norm_aspect == 'portrait':
                return PackagingPlan(
                    caption_owner='html_template',
                    motion_channel='motion_v3',
                    needs_reencode=True,
                    burn_classic_subtitles=False,
                    burn_automotion_captions=False,
                    allow_motion_v3=True,
                    allow_automotion=False,
                    template_id=norm_tpl,
                    motion_policy=policy,
                    reason='html_template_with_opt_in_motion_v3',
                )
            return PackagingPlan(
                caption_owner='html_template',
                motion_channel='none',
                needs_reencode=False,
                burn_classic_subtitles=False,
                burn_automotion_captions=False,
                allow_motion_v3=False,
                allow_automotion=False,
                template_id=norm_tpl,
                motion_policy=policy,
                reason='html_template_self_contained',
            )

        # 2. Classic / downgraded path: at most one motion channel, never double-burn captions.
        if automotion_enabled and norm_aspect in AUTOMOTION_ASPECTS:
            return PackagingPlan(
                caption_owner='automotion',
                motion_channel='automotion',
                needs_reencode=True,
                burn_classic_subtitles=False,
                burn_automotion_captions=subs,
                allow_motion_v3=False,
                allow_automotion=True,
                template_id=norm_tpl,
                motion_policy=policy,
                reason='classic_with_automotion',
            )

        if motion_v3_enabled and norm_aspect == 'portrait':
            return PackagingPlan(
                caption_owner='classic_burn',
                motion_channel='motion_v3',
                needs_reencode=True,
                burn_classic_subtitles=subs,
                burn_automotion_captions=False,
                allow_motion_v3=True,
                allow_automotion=False,
                template_id=norm_tpl,
                motion_policy=policy,
                reason='classic_with_motion_v3',
            )

        return PackagingPlan(
            caption_owner='classic_burn',
            motion_channel='none',
            needs_reencode=False,
            burn_classic_subtitles=subs,
            burn_automotion_captions=False,
            allow_motion_v3=False,
            allow_automotion=False,
            template_id=norm_tpl,
            motion_policy=policy,
            reason='classic_plain',
        )

    @classmethod
    def from_render_result(
        cls,
        result: Any,
        *,
        html_template: str | None = None,
        aspect: str | None = 'portrait',
        subtitles_enabled: bool = True,
        motion_v3_enabled: bool = False,
        automotion_enabled: bool = False,
        template_motion_policy: str | None = None,
    ) -> PackagingPlan:
        """Read the plan stamped by encoder.py, or resolve deterministically if absent."""
        degraded = bool(isinstance(result, dict) and result.get('degraded_plain_render'))
        if degraded:
            return cls.resolve(
                html_template=html_template,
                overlay_active=False,
                aspect=aspect,
                subtitles_enabled=subtitles_enabled,
                motion_v3_enabled=motion_v3_enabled,
                automotion_enabled=automotion_enabled,
                degraded_plain_render=True,
                template_motion_policy=template_motion_policy,
            )
        if isinstance(result, dict) and isinstance(result.get('packaging_plan'), dict):
            try:
                return PackagingPlan.from_dict(result['packaging_plan'])
            except (KeyError, TypeError, ValueError):
                pass
        overlay_active = bool(html_template and html_template != 'classic')
        return cls.resolve(
            html_template=html_template,
            overlay_active=overlay_active,
            aspect=aspect,
            subtitles_enabled=subtitles_enabled,
            motion_v3_enabled=motion_v3_enabled,
            automotion_enabled=automotion_enabled,
            degraded_plain_render=False,
            template_motion_policy=template_motion_policy,
        )
