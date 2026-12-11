"""Single-pass atomic Viewer-First FFmpeg filtergraph composition for AutoMotion Stage 4."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CleanClipBundle,
    FootageProfile,
    RenderedCueArtifact,
)


def _s4():
    from backend.services.studio.automotion import stage4_compositor as m
    return m


def composite_viewer_first_film(
    clean_clip: CleanClipBundle,
    footage_profile: FootageProfile | None,
    artifacts: list[RenderedCueArtifact],
    output_mp4_path: Path | str,
    *,
    art_direction: ArtDirectionSpec | None = None,
    work_dir: Path | str | None = None,
    enable_sfx: bool = True,
    burn_captions: bool = True,
    auto_materialize_strap: bool = False,
    fps: int = 30,
) -> str:
    """Single-pass atomic Viewer-First FFmpeg stage compositor producing 1080x1920 MP4."""
    s4 = _s4()
    dest_mp4 = Path(output_mp4_path)
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(work_dir) if work_dir is not None else Path(s4.tempfile.mkdtemp(prefix="automotion_v8_stage_"))
    tmp_dir.mkdir(parents=True, exist_ok=True)

    base_video = Path(clean_clip.clean_video_path or clean_clip.source_video_path)
    if not base_video.is_file():
        raise FileNotFoundError(f"Clean clip video does not exist: {base_video}")

    src_w, src_h, probed_dur = s4.probe_video_stream(base_video)
    duration_sec = min(probed_dur, float(clean_clip.duration_sec)) if clean_clip.duration_sec > 0 else probed_dur
    target_fps = max(24, min(60, int(fps or 30)))

    all_artifacts = list(artifacts or [])
    # Optional convenience auto-materialization when caller invokes compositor standalone without pipeline strap cue
    if (
        auto_materialize_strap
        and clean_clip.requires_context_strap
        and clean_clip.context_strap_text
        and not any(a.stage_mode == "editorial_strap" for a in all_artifacts)
    ):
        strap_cue = s4.build_editorial_strap_cue(clean_clip, duration_sec=min(3.2, duration_sec * 0.45))
        strap_art = s4.render_cue_artifact(
            strap_cue,
            art_direction,
            tmp_dir / "auto_strap",
            footage_profile=footage_profile,
            clean_clip=clean_clip,
            fps=target_fps,
        )
        all_artifacts.insert(0, strap_art)

    # Filter to existing .mov overlay files and snap start/end to exact frame boundaries
    _mode_z_rank = {
        "split_stage": 0,
        "canvas_corner_pip": 1,
        "full_canvas_vo": 2,
        "in_frame_callout": 3,
        "in_frame_kinetic": 4,
        "editorial_strap": 5,
    }
    staged_items: list[dict[str, Any]] = []
    total_frames = max(2, int(round(duration_sec * target_fps)))
    for art in sorted(all_artifacts, key=lambda a: (float(a.start), _mode_z_rank.get(a.stage_mode, 9))):
        mov_p = Path(art.frames_dir_or_mov)
        if not mov_p.is_file():
            s4.logger.warning("Skipping missing cue overlay file: %s", mov_p)
            continue
        s_frame = max(0, min(total_frames - 2, int(round(float(art.start) * target_fps))))
        e_frame = max(s_frame + 1, min(total_frames, int(round(float(art.end) * target_fps))))
        s_exact = s_frame / float(target_fps)
        e_exact = e_frame / float(target_fps)
        # Half-frame offset gate eliminates floating-point boundary race across all synchronized layers!
        half_dt = 0.35 / float(target_fps)
        s_gate = max(0.0, s_exact - half_dt) if s_frame > 0 else -0.01
        e_gate = e_exact - half_dt

        pip_rect_even: tuple[int, int, int, int] | None = None
        is_light_canvas = False
        if art.stage_mode in ("full_canvas_vo", "canvas_corner_pip"):
            is_light_canvas = s4._is_artifact_light_surface(art, art_direction)
        if art.stage_mode == "canvas_corner_pip":
            _, raw_pip_r = s4.resolve_pip_reserved_rect_1080x1920(
                "canvas_corner_pip",
                getattr(art, "pip_corner", "none"),
                getattr(art, "pip_reserved_rect_1080x1920", None),
            )
            assert raw_pip_r is not None
            px, py, pw, ph = raw_pip_r
            pw_e = max(180, (int(pw) // 2) * 2)
            ph_e = max(180, (int(ph) // 2) * 2)
            pip_rect_even = (int(px), int(py), pw_e, ph_e)

        staged_items.append(
            {
                "artifact": art,
                "mov": mov_p,
                "mode": art.stage_mode,
                "s_frame": s_frame,
                "e_frame": e_frame,
                "s_exact": s_exact,
                "e_exact": e_exact,
                "s_gate": s_gate,
                "e_gate": e_gate,
                "dur_exact": max(1.0 / target_fps, e_exact - s_exact),
                "pip_rect": pip_rect_even,
                "is_light_canvas": is_light_canvas,
            }
        )

    split_items = [it for it in staged_items if it["mode"] == "split_stage"]
    corner_pip_items = [it for it in staged_items if it["mode"] == "canvas_corner_pip" and it["pip_rect"] is not None]
    canvas_takeover_windows = [
        (it["s_exact"], it["e_exact"])
        for it in staged_items
        if it["mode"] in ("split_stage", "canvas_corner_pip", "full_canvas_vo")
    ]
    light_paper_windows = [
        (it["s_exact"], it["e_exact"])
        for it in staged_items
        if it["mode"] in ("canvas_corner_pip", "full_canvas_vo") and it["is_light_canvas"]
    ]

    # Resolve frame-accurate Editorial Cinema 16:9 safeguard windows for wide_graphic_zones (outside canvas takeovers)
    is_wide_source = (src_w > src_h) or (
        footage_profile is not None and getattr(footage_profile, "aspect_source", "") == "wide_16_9"
    )
    raw_wg_zones = (
        list(getattr(footage_profile, "wide_graphic_zones", None) or [])
        if (footage_profile is not None and is_wide_source)
        else []
    )
    wg_windows_raw = s4._resolve_wide_graphic_windows(raw_wg_zones, canvas_takeover_windows, duration_sec)
    wg_items: list[dict[str, float]] = []
    half_dt_wg = 0.35 / float(target_fps)
    for ws, we in wg_windows_raw:
        ws_f = max(0, min(total_frames - 2, round(ws * target_fps)))
        we_f = max(ws_f + 1, min(total_frames, round(we * target_fps)))
        ws_ex = ws_f / float(target_fps)
        we_ex = we_f / float(target_fps)
        wg_items.append(
            {
                "s_exact": ws_ex,
                "e_exact": we_ex,
                "s_gate": max(0.0, ws_ex - half_dt_wg) if ws_f > 0 else -0.01,
                "e_gate": we_ex - half_dt_wg,
            }
        )

    burned_sub_mode, eff_src_h, burned_mask_y = s4._resolve_burned_subtitle_treatment(
        src_w, src_h, footage_profile
    )

    portrait_scene, fallback_cx = s4._build_portrait_framing_scene(
        src_w,
        src_h,
        duration_sec,
        footage_profile,
        eff_src_h=eff_src_h,
        base_video=base_video,
        target_fps=target_fps,
    )
    fit_windows = s4.framing.fit_spans(portrait_scene)

    non_portrait_windows = (
        canvas_takeover_windows
        + [(w["s_exact"], w["e_exact"]) for w in wg_items]
        + fit_windows
    )
    portrait_stretches = s4._compute_unbroken_portrait_stretches(
        duration_sec, non_portrait_windows, min_stretch_sec=8.0
    )

    inputs: list[str] = ["-i", str(base_video)]
    for it in staged_items:
        inputs.extend(["-i", str(it["mov"])])
        it["input_idx"] = inputs.count("-i") - 1

    mask_input_idx: int | None = None
    if split_items:
        mask_png = s4._write_speaker_window_mask(tmp_dir / "split_speaker_mask.png")
        inputs.extend(["-loop", "1", "-i", str(mask_png)])
        mask_input_idx = inputs.count("-i") - 1

    wg_mask_input_idx: int | None = None
    if wg_items:
        wg_mask_png = s4._write_wide_cinema_mask(tmp_dir / "wide_cinema_mask.png")
        inputs.extend(["-loop", "1", "-i", str(wg_mask_png)])
        wg_mask_input_idx = inputs.count("-i") - 1

    pip_asset_indices: dict[tuple[int, int, bool], tuple[int, int]] = {}
    for it in corner_pip_items:
        _, _, pw, ph = it["pip_rect"]
        akey = (pw, ph, bool(it["is_light_canvas"]))
        if akey not in pip_asset_indices:
            m_png, d_png = s4._write_corner_pip_mask_and_decor(
                tmp_dir, pw, ph, art_direction, bool(it["is_light_canvas"])
            )
            inputs.extend(["-loop", "1", "-i", str(m_png)])
            m_idx = inputs.count("-i") - 1
            inputs.extend(["-loop", "1", "-i", str(d_png)])
            d_idx = inputs.count("-i") - 1
            pip_asset_indices[akey] = (m_idx, d_idx)
        it["pip_mask_idx"], it["pip_decor_idx"] = pip_asset_indices[akey]

    captions = list(clean_clip.captions or [])
    if not captions and clean_clip.srt_path:
        captions = s4._parse_srt_fallback(clean_clip.srt_path)

    ass_path: Path | None = None
    caption_mov_idx: int | None = None
    if burn_captions and captions:
        if s4._ffmpeg_supports_ass_filter():
            ass_path = s4._write_viewer_first_ass(
                captions,
                tmp_dir / "viewer_short_captions.ass",
                duration_sec,
                light_paper_windows=light_paper_windows,
                art_direction=art_direction,
            )
        else:
            cap_mov = s4._render_pillow_caption_mov_fallback(
                captions,
                duration_sec,
                target_fps,
                tmp_dir / "pillow_captions.mov",
                light_paper_windows=light_paper_windows,
                art_direction=art_direction,
            )
            if cap_mov is not None:
                inputs.extend(["-i", str(cap_mov)])
                caption_mov_idx = inputs.count("-i") - 1

    sfx_triggers_ms: list[int] = [
        max(0, int(round(it["s_exact"] * 1000.0)))
        for it in staged_items
        if enable_sfx
        and it["mode"] in ("split_stage", "canvas_corner_pip", "full_canvas_vo", "in_frame_callout", "in_frame_kinetic")
        and it["s_exact"] >= 0.15
    ]
    has_src_audio = s4.audio.has_audio(base_video)
    sfx_input_idx: int | None = None
    if has_src_audio and sfx_triggers_ms:
        sfx_wav = s4._write_tactile_sfx_wav(tmp_dir / "tactile_micro_sfx.wav")
        inputs.extend(["-i", str(sfx_wav)])
        sfx_input_idx = inputs.count("-i") - 1

    # -----------------------------------------------------------------------
    # Build Single-Pass Atomic FFmpeg Filtergraph
    # -----------------------------------------------------------------------
    fc: list[str] = []
    tint_hex = s4._resolve_ambient_tint_hex(art_direction, footage_profile)

    # Lock source clock to deterministic frame grid (+ clean 16:9 native burned-subtitle pre-crop / mask when detected)
    src_branches = ["[vsrc_port]"]
    if split_items:
        src_branches.append("[vsrc_169]")
    if wg_items:
        src_branches.append("[vsrc_wg]")
    for idx_p in range(len(corner_pip_items)):
        src_branches.append(f"[vpip_src_{idx_p}]")

    src_pre_chain = f"[0:v]fps={target_fps},setpts=N/({target_fps}*TB)"
    if burned_sub_mode == "precrop" and eff_src_h < src_h:
        src_pre_chain = f"{src_pre_chain},crop=iw:{eff_src_h}:0:0"
    elif burned_sub_mode == "blur_mask" and burned_mask_y is not None:
        mask_h = max(16, src_h - burned_mask_y)
        fc.append(
            f"{src_pre_chain},split=2[vbs_main][vbs_band];"
            f"[vbs_band]crop=iw:{mask_h}:0:{burned_mask_y},gblur=sigma=28,eq=brightness=-0.10:contrast=0.80[vbs_blur];"
            f"[vbs_main][vbs_blur]overlay=0:{burned_mask_y}[vsrc_cleaned]"
        )
        src_pre_chain = "[vsrc_cleaned]null"

    if len(src_branches) > 1:
        fc.append(f"{src_pre_chain},split={len(src_branches)}{''.join(src_branches)}")
    else:
        fc.append(f"{src_pre_chain}[vsrc_port]")
    port_in = "[vsrc_port]"

    fc.append(s4._adapt_framing_layout_filter(portrait_scene, fallback_cx, port_in, "[vport_framed]", tint_hex))
    breath_flt = s4._build_breathing_zoom_filter(portrait_stretches)

    # lutyuv=y='max(val,18)' stays native YUV while preventing dead pure #000000 digital black bands
    if breath_flt != "null":
        fc.append(f"[vport_framed]{breath_flt},format=yuv420p,lutyuv=y='max(val,18)'[vport]")
    else:
        fc.append("[vport_framed]format=yuv420p,lutyuv=y='max(val,18)'[vport]")

    cur_v = "[vport]"

    # Shared OKLCH color-matched blurred editorial ambient backdrop for split_stage & wide_graphic_zones
    amb_windows = split_items + wg_items
    if amb_windows:
        amb_enable = "+".join(
            f"between(t,{it['s_gate']:.6f},{it['e_gate']:.6f})" for it in amb_windows
        )
        fc.append(f"{cur_v}split=2[vport_main][vport_amb]")
        fc.append(
            f"[vport_amb]gblur=sigma=28,eq=contrast=0.58:brightness=0.02:saturation=0.72,"
            f"drawbox=x=0:y=0:w={s4.CANVAS_W}:h={s4.CANVAS_H}:color={tint_hex}@0.62:t=fill,"
            f"format=yuv420p,lutyuv=y='max(val,24)'[vamb]"
        )
        fc.append(f"[vport_main][vamb]overlay=0:0:enable='{amb_enable}'[vstage_bg]")
        cur_v = "[vstage_bg]"

    if split_items and mask_input_idx is not None:
        split_enable = "+".join(
            f"between(t,{it['s_gate']:.6f},{it['e_gate']:.6f})" for it in split_items
        )
        # Lower 32% (1008x568 at (36, 1084)): Native 16:9 source window preserving full head, chin, shoulders & gestures!
        if src_w >= eff_src_h:
            sp_crop = (
                f"scale={s4.SPLIT_SPEAKER_W}:{s4.SPLIT_SPEAKER_H}:force_original_aspect_ratio=increase,"
                f"crop={s4.SPLIT_SPEAKER_W}:{s4.SPLIT_SPEAKER_H}:(iw-{s4.SPLIT_SPEAKER_W})/2:(ih-{s4.SPLIT_SPEAKER_H})/2"
            )
        else:
            cy_frac = s4._extract_face_center_y_frac(footage_profile, src_h, eff_src_h=eff_src_h)
            scaled_sp_h = max(s4.SPLIT_SPEAKER_H + 2, round(s4.SPLIT_SPEAKER_W * (eff_src_h / float(max(1, src_w))) / 2.0) * 2)
            crop_sp_y = max(0, min(scaled_sp_h - s4.SPLIT_SPEAKER_H, round(cy_frac * scaled_sp_h - s4.SPLIT_SPEAKER_H * 0.46)))
            sp_crop = f"scale={s4.SPLIT_SPEAKER_W}:{scaled_sp_h},crop={s4.SPLIT_SPEAKER_W}:{s4.SPLIT_SPEAKER_H}:0:{crop_sp_y}"

        fc.append(
            f"[vsrc_169]{sp_crop},setsar=1,"
            f"drawbox=x=0:y=0:w={s4.SPLIT_SPEAKER_W}:h={s4.SPLIT_SPEAKER_H}:color=0xF2ECE1@0.22:t=2,"
            f"format=rgba[vsp_raw]"
        )
        fc.append(f"[{mask_input_idx}:v]fps={target_fps},format=gray[vsp_mask]")
        fc.append("[vsp_raw][vsp_mask]alphamerge[vsp_win]")
        fc.append(
            f"{cur_v}[vsp_win]overlay={s4.SPLIT_SPEAKER_X}:{s4.SPLIT_SPEAKER_Y}:"
            f"shortest=1:eof_action=pass:enable='{split_enable}'[vwith_sp]"
        )
        cur_v = "[vwith_sp]"

    if wg_items and wg_mask_input_idx is not None:
        # Editorial Cinema 16:9 Uncropped Safeguard (1008x567 at (36, 640)) preserving 100% of left..right banners/slides!
        wg_enable = "+".join(
            f"between(t,{w['s_gate']:.6f},{w['e_gate']:.6f})" for w in wg_items
        )
        fc.append(
            f"[vsrc_wg]format=rgba,"
            f"scale=w='if(gt(iw/ih,{s4.WIDE_CINEMA_W}/{s4.WIDE_CINEMA_H}),{s4.WIDE_CINEMA_W},trunc({s4.WIDE_CINEMA_H}*iw/ih))':"
            f"h='if(gt(iw/ih,{s4.WIDE_CINEMA_W}/{s4.WIDE_CINEMA_H}),trunc({s4.WIDE_CINEMA_W}*ih/iw),{s4.WIDE_CINEMA_H})',"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=0xF2ECE1@0.24:t=2,"
            f"pad={s4.WIDE_CINEMA_W}:{s4._WIDE_CINEMA_STREAM_H}:({s4.WIDE_CINEMA_W}-iw)/2:trunc(({s4.WIDE_CINEMA_H}-ih)/2):color=0x00000000,setsar=1[vwg_raw]"
        )
        fc.append(f"[{wg_mask_input_idx}:v]fps={target_fps},format=gray[vwg_mask]")
        fc.append("[vwg_raw][vwg_mask]alphamerge[vwg_win]")
        fc.append(
            f"{cur_v}[vwg_win]overlay={s4.WIDE_CINEMA_X}:{s4.WIDE_CINEMA_Y}:"
            f"shortest=1:eof_action=pass:enable='{wg_enable}'[vwith_wg]"
        )
        cur_v = "[vwith_wg]"

    # Overlay every rendered Code-as-IR artifact across all 6 StageModes
    pip_branch_cursor = 0
    for k, it in enumerate(staged_items):
        in_i = it["input_idx"]
        ov_lbl = f"[vov_src_{k}]"
        nxt_v = f"[vov_out_{k}]"
        gate_expr = f"between(t,{it['s_gate']:.6f},{it['e_gate']:.6f})"

        if it["mode"] == "editorial_strap" and it["dur_exact"] >= 0.6:
            fade_d = min(0.22, it["dur_exact"] * 0.22)
            fade_out_st = max(0.05, it["dur_exact"] - fade_d)
            fc.append(
                f"[{in_i}:v]fps={target_fps},format=rgba,"
                f"fade=t=in:st=0:d={fade_d:.3f}:alpha=1,"
                f"fade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}:alpha=1,"
                f"setpts=PTS+{it['s_exact']:.6f}/TB{ov_lbl}"
            )
        elif it["mode"] == "full_canvas_vo" and it["dur_exact"] >= 0.7:
            # 180ms crisp dissolve into 100% full-canvas voiceover animation and back to live speaker
            fade_d = min(0.18, it["dur_exact"] * 0.18)
            fade_out_st = max(0.05, it["dur_exact"] - fade_d)
            fc.append(
                f"[{in_i}:v]fps={target_fps},format=rgba,"
                f"fade=t=in:st=0:d={fade_d:.3f}:alpha=1,"
                f"fade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}:alpha=1,"
                f"setpts=PTS+{it['s_exact']:.6f}/TB{ov_lbl}"
            )
        else:
            fc.append(f"[{in_i}:v]fps={target_fps},format=rgba,setpts=PTS+{it['s_exact']:.6f}/TB{ov_lbl}")

        fc.append(
            f"{cur_v}{ov_lbl}overlay=0:0:shortest=0:eof_action=pass:"
            f"enable='{gate_expr}'{nxt_v}"
        )
        cur_v = nxt_v

        # For canvas_corner_pip: atomically composite shot-segmented rounded corner speaker + 3px border/shadow on exact same gate_expr!
        if it["mode"] == "canvas_corner_pip" and it["pip_rect"] is not None:
            px, py, pw, ph = it["pip_rect"]
            pip_src_lbl = f"[vpip_src_{pip_branch_cursor}]"
            pip_branch_cursor += 1
            pip_crop_chain = s4._build_corner_pip_crop_filter(
                src_w,
                eff_src_h,
                pw,
                ph,
                portrait_scene,
                fallback_cx,
                footage_profile,
                orig_src_h=src_h,
            )
            fc.append(f"{pip_src_lbl}{pip_crop_chain}[vpip_raw_{k}]")
            fc.append(f"[{it['pip_mask_idx']}:v]fps={target_fps},format=gray[vpip_msk_{k}]")
            fc.append(f"[vpip_raw_{k}][vpip_msk_{k}]alphamerge[vpip_win_{k}]")
            fc.append(
                f"{cur_v}[vpip_win_{k}]overlay={px}:{py}:shortest=1:eof_action=pass:"
                f"enable='{gate_expr}'[vpip_sp_{k}]"
            )
            fc.append(f"[{it['pip_decor_idx']}:v]fps={target_fps},format=rgba[vpip_dec_{k}]")
            fc.append(
                f"[vpip_sp_{k}][vpip_dec_{k}]overlay={px - s4._PIP_SHADOW_PAD}:{py - s4._PIP_SHADOW_PAD}:"
                f"shortest=1:eof_action=pass:enable='{gate_expr}'[vpip_done_{k}]"
            )
            cur_v = f"[vpip_done_{k}]"

    # Continuous Unbroken Burned Short Captions in Golden Mobile Reading Zone (MarginV=420, y_bottom=1500, crisp 4.2px stroke, 0 shadow cloud)
    if ass_path is not None and ass_path.is_file():
        esc_ass = s4._escape_ffmpeg_filter_path(ass_path)
        fc.append(f"{cur_v}ass='{esc_ass}'[vfinal]")
        cur_v = "[vfinal]"
    elif caption_mov_idx is not None:
        fc.append(f"[{caption_mov_idx}:v]fps={target_fps},format=rgba[vcap_band]")
        fc.append(f"{cur_v}[vcap_band]overlay=0:{s4._GOLDEN_CAPTION_BAND_Y}:shortest=1:eof_action=pass[vfinal]")
        cur_v = "[vfinal]"

    # Audio graph: preserve original speech + subtle -18dB tactile micro-SFX without ducking or clipping
    audio_map_args: list[str]
    if has_src_audio and sfx_input_idx is not None and sfx_triggers_ms:
        sfx_pads: list[str] = []
        for idx_s, delay_ms in enumerate(sfx_triggers_ms):
            lbl = f"[asfx_{idx_s}]"
            if delay_ms > 0:
                fc.append(f"[{sfx_input_idx}:a]adelay={delay_ms}|{delay_ms}{lbl}")
            else:
                fc.append(f"[{sfx_input_idx}:a]anull{lbl}")
            sfx_pads.append(lbl)
        fc.append(
            f"[0:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[amain];"
            f"[amain]{''.join(sfx_pads)}amix=inputs={len(sfx_pads) + 1}:"
            f"duration=first:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.96:level=disabled[aout]"
        )
        audio_map_args = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    elif has_src_audio:
        audio_map_args = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"]
    else:
        audio_map_args = ["-an"]

    filter_complex = ";".join(fc)

    def _build_cmd(enc_name: str) -> list[str]:
        return [
            s4.get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            cur_v,
            *audio_map_args,
            *s4.video_encoder.h264_args(s4.CANVAS_W, s4.CANVAS_H, enc_name, fps=target_fps),
            "-t",
            f"{duration_sec:.3f}",
            "-movflags",
            "+faststart",
            str(dest_mp4),
        ]

    def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return s4.subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False)

    completed = s4.video_encoder.run_with_fallback(_build_cmd, _run_cmd)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Stage 4 Viewer-First FFmpeg composition failed (exit={completed.returncode}): {completed.stderr}"
        )

    return str(dest_mp4.resolve())
