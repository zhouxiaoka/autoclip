"""Cover generation execution, fidelity retry loop, audit recording, and atomic persistence."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import uuid
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone

from PIL import Image

from backend.core.llm_telemetry import sanitize_model

logger = logging.getLogger("backend.services.cover_brief")


def _cb():
    from backend.services import cover_brief

    return cover_brief


def fingerprint(b, provider, model):
    data = [_cb().VERSION, b.model_dump(by_alias=True), provider, model]
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def record(b, *, method, check, provider="", model="", prompt=None, reason=None, transform=None):
    cb = _cb()
    return dict(
        schema_version=1,
        prompt_version=cb.VERSION,
        brief=b.model_dump(by_alias=True),
        prompt=prompt,
        provider=provider,
        model=sanitize_model(model) if model else "",
        export_spec=b.export_spec,
        fingerprint=cb.fingerprint(b, provider, model),
        result=method,
        validation="unavailable" if method == "model" else check,
        checks=dict(
            text=check,
            dimensions="passed" if method != "failed" else "unavailable",
            source_pixels="passed" if method == "local_design" else "unavailable",
            typography="passed" if transform else "unavailable",
            selected_face_geometry="passed" if transform and b.source.get("face_box") else "unavailable",
            editorial_identity="unavailable" if method == "model" else "not_applicable",
        ),
        visual_review="pending",
        fallback_reason=reason,
        transform=transform,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def begin(key):
    from backend.services.studio import store

    with store.lock:
        token = uuid.uuid4().hex
        _cb().atomic(key.with_suffix(".request"), token.encode())
        return token


@contextmanager
def commit(key, token):
    from backend.services.studio import store

    with store.lock:
        if key.with_suffix(".request").read_text() != token:
            raise ValueError("封面请求已由新版本取代")
        yield


class Rejected(ValueError):
    def __init__(self, message, audit):
        super().__init__(message)
        self.audit = audit


def record_rejection(path, token, rejection):
    cb = _cb()
    with cb.commit(path, token):
        cb.atomic(
            path.with_suffix(".last-failure.json"),
            json.dumps(
                dict(rejection.audit, request_id=token, previous_preserved=True),
                ensure_ascii=False,
            ).encode(),
        )
        logger.warning(
            "Cover model rejected: file=%s provider=%s model=%s attempts=%d fallback_reason=%s",
            path.name,
            rejection.audit.get("provider") or "",
            rejection.audit.get("model") or "",
            int(rejection.audit.get("attempts") or 0),
            rejection.audit.get("fallback_reason"),
        )


def atomic(path, data):
    tmp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_bytes(data)
        _cb().os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _repair_prompt(b, fidelity, layout):
    aspect_names = {
        "identity": "人物身份或五官",
        "hands": "原帧外的手或改变的手势",
        "pose": "姿态",
        "orientation": "人物朝向",
        "facing": "人物朝向",
        "body_boundary": "超出原帧的躯干或衣袖",
        "background": "现场背景",
    }
    issues = [
        aspect_names[key]
        for key in dict.fromkeys(fidelity.get("changed", []) + fidelity.get("uncertain", []))
        if key in aspect_names
    ]
    observations = fidelity.get("observations") or {}
    left, top, right, bottom = layout.bbox_pct
    instructions = [
        "直接制作一张可发布的完整摄影封面。唯一输入照片就是最终封面的摄影原件。"
        "把原照片当作锁定的照片图层，保持现场纹理、光线、衣服与脸部细节。通过同一张照片的等比裁切适配画幅，"
        "保持主体朝向和照片下边缘，不能从胸像拉远成为半身像。如果空间不足，使用纯色排版边栏，摄影区域停在原帧边界。",
        "现场核对要点："
        + "、".join(issues)
        + "。"
        "辨认可见的面部和手臂边缘及人物背后可对应的物件，保持原样。不要重新布光、锐化、叠加颗粒或美术滤镜。",
        "批准标题：" + b.copy_spec["exact_text"],
        f"画幅 {b.export_spec['width']}×{b.export_spec['height']}。标题墨迹范围约为画宽 {left:g}% 至 {right:g}%，"
        f"画高 {top:g}% 至 {bottom:g}%。对齐方式 {layout.align}。按下列行序排字，保持层级和行间距：",
    ]
    for i, line in enumerate(layout.lines, 1):
        instructions.append(
            f"第{i}行「{line.text}」 字重 {line.weight}，字高约为画高 {line.height_pct:g}%，基色 {line.color}。"
        )
    if layout.emphasis:
        instructions.append(f"「{layout.emphasis}」整体使用 {layout.emphasis_color}，保留其原有断行。")
    if isinstance(observations.get("reference_hands"), int):
        instructions.append(f"源帧中可见 {observations['reference_hands']} 只手。不得增加手、手指、衣袖或躯干。")
    if b.copy_spec["secondary_text"]:
        instructions.append("批准的副文案：" + " / ".join(b.copy_spec["secondary_text"]))
    instructions.append("直接交付一张带上述标题的成品。版式参数和摄影说明不出现在画内。")
    return "\n".join(instructions)


def make(b, frame, cfg, *, can_send, generate, check, previous=False, allow_model=True):
    """Both producers use this decision, including the bounded edit retry and the same-frame fallback."""
    from backend.core.image_providers import ImageError, ImageRequest
    from backend.services import cover_fidelity

    cb = _cb()
    if not frame or hashlib.sha256(frame).hexdigest() != b.source["frame_sha256"]:
        raise ValueError("实际参考图与设计简报不符")
    spec = b.export_spec
    size = (spec["width"], spec["height"])
    prompt = None
    reason = None
    verify = None
    attempts = 0
    comparisons = []
    layout_reference = None
    if b.status == "constraint_conflict":
        raise ValueError(b.issues[-1]["message"])
    if b.status == "needs_source_validation":
        if previous:
            raise ValueError("缺少文案来源，已保留原封面")
        if b.source.get("kind") in ("style_reference", "reference_cover", "unverified"):
            raise ValueError("需要核实原素材，无法使用参考案例作为封面")
        return cb.fit_model(frame, size), cb.record(
            b, method="source_frame", check="unavailable", reason=b.status
        )
    if b.permissions["mode"] == "editorial_edit":
        if not allow_model:
            if not can_send:
                reason = "frame_sending_disabled"
            elif not (cfg.enabled and cfg.configured):
                reason = "image_service_unavailable"
        elif can_send and cfg.enabled and cfg.configured:
            prompt = cb.compile_prompt(b)
            req = ImageRequest(
                prompt=prompt,
                width=size[0],
                height=size[1],
                reference=frame,
                model=cfg.model,
            )
            for _ in range(2):
                attempts += 1
                try:
                    image = generate(req)
                    data = cb.fit_model(image, size)
                    fidelity = cover_fidelity.compare(frame, image, layout_reference)
                    comparisons.append(fidelity)
                    verify = None
                    if fidelity["status"] != "passed":
                        reason = "subject_changed" if fidelity["status"] == "failed" else "fidelity_unavailable"
                        if fidelity.get("changed") == ["title_layout"]:
                            reason = "cover_layout_changed"
                        if fidelity.get("changed") == ["photo_quality"]:
                            reason = "cover_photo_degraded"
                        if attempts == 1 and (fidelity.get("changed") or fidelity.get("uncertain")):
                            layout = cover_fidelity.read_title_layout(image, b.copy_spec["exact_text"])
                            if layout is None:
                                fidelity["title_layout_read"] = "unavailable"
                                break
                            fidelity["title_layout_read"] = layout.model_dump()
                            layout_reference = image
                            req = replace(req, prompt=_repair_prompt(b, fidelity, layout))
                            continue
                        break
                    verify = check(
                        data,
                        [b.copy_spec["exact_text"], *b.copy_spec["secondary_text"]],
                    )
                except (ImageError, OSError) as exc:
                    reason = (
                        "unsupported_edit"
                        if getattr(exc, "unsupported_edit", False)
                        else "image_service_unavailable"
                    )
                    break
                if verify is True:
                    audit = cb.record(
                        b,
                        method="model",
                        check="passed",
                        provider=cfg.provider,
                        model=cfg.model,
                        prompt=req.prompt,
                    )
                    audit.update(
                        attempts=attempts,
                        model_original_sha256=fidelity["candidate_sha256"],
                        model_fidelity=fidelity,
                        fidelity_attempts=comparisons,
                    )
                    audit["checks"]["editorial_identity"] = "passed"
                    audit["_original_bytes"] = image
                    return data, audit
                reason = "text_unavailable" if verify is None else "text_mismatch"
                if verify is None or attempts == 2:
                    break

                req = replace(
                    req,
                    prompt=prompt + "\n校正上一版的文字：逐字核对批准文案，去除重复和额外文字。",
                )
            prompt = req.prompt if attempts == 2 else prompt
        else:
            reason = "frame_sending_disabled" if not can_send else "image_service_unavailable"
    local_layout_missing = not b.design.get("typesetting")
    reviewed_repair = len(comparisons) == 2 and comparisons[0]["status"] != "passed"
    if previous and (local_layout_missing or (attempts and not reviewed_repair)):
        audit = cb.record(
            b,
            method="failed",
            check="passed" if verify is True else "unavailable" if verify is None else "failed",
            provider=cfg.provider,
            model=cfg.model,
            prompt=prompt,
            reason=reason,
        )
        audit.update(
            attempts=attempts,
            model_fidelity=comparisons[-1] if comparisons else None,
            fidelity_attempts=comparisons,
        )
        raise Rejected(
            "模型结果未通过验证，已保留原封面" if attempts else "无法在原帧上排版，已保留原封面", audit
        )
    if local_layout_missing:
        audit = cb.record(
            b,
            method="source_frame",
            check="unavailable",
            reason=reason or "local_typesetting",
            prompt=prompt,
            provider=cfg.provider if attempts else "",
            model=cfg.model if attempts else "",
        )
        audit.update(
            attempts=attempts,
            model_fidelity=comparisons[-1] if comparisons else None,
            fidelity_attempts=comparisons,
        )
        return cb.fit_model(frame, size), audit
    image, transform = cb.render(frame, b)
    audit = cb.record(
        b,
        method="local_design",
        check="passed",
        transform=transform,
        reason=reason,
        prompt=prompt,
        provider=cfg.provider if attempts else "",
        model=cfg.model if attempts else "",
    )
    audit.update(
        attempts=attempts,
        model_fidelity=comparisons[-1] if comparisons else None,
        fidelity_attempts=comparisons,
        model_text_validation=("failed" if verify is False else "unavailable") if attempts else None,
    )
    return image, audit


def stored_path(meta_path, legacy, field="artifact"):
    try:
        name = json.loads(meta_path.read_text(encoding="utf-8")).get(field, "")
        if isinstance(name, str) and re.fullmatch(r"[a-f0-9]{32}-(cover|frame)\.jpg", name):
            return meta_path.parent / "versions" / name
    except (FileNotFoundError, ValueError, AttributeError):
        pass
    return legacy


def save(meta_path, token, data, frame, metadata):
    cb = _cb()
    with cb.commit(meta_path, token):
        versions = meta_path.parent / "versions"
        versions.mkdir(exist_ok=True)
        img_name, frame_name = token + "-cover.jpg", token + "-frame.jpg"
        metadata = dict(metadata)
        original = metadata.pop("_original_bytes", None)
        if original is not None:
            extension = Image.open(io.BytesIO(original)).format.lower()
            metadata["model_original_file"] = f"{token}-original.{extension}"
            cb.atomic(versions / metadata["model_original_file"], original)
        cb.atomic(versions / img_name, data)
        cb.atomic(versions / frame_name, frame)
        cb.atomic(
            meta_path,
            json.dumps(
                dict(
                    metadata,
                    request_id=token,
                    result_version=token,
                    artifact=img_name,
                    reference_file=frame_name,
                ),
                ensure_ascii=False,
            ).encode(),
        )
        logger.info(
            "Cover artifact saved: file=%s result=%s provider=%s model=%s attempts=%d fallback_reason=%s",
            meta_path.name,
            metadata.get("result") or "",
            metadata.get("provider") or "",
            metadata.get("model") or "",
            int(metadata.get("attempts") or 0),
            metadata.get("fallback_reason"),
        )
