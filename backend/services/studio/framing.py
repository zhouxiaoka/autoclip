"""Shot-aware framing facade for portrait crop layout; composes domain modules from `framing_parts/`.

Work in shots, not on a clock. Each scene is first split at hard cuts (ffmpeg scene-change scores)
and at dissolves, then every shot is classified from frame pairs taken about once a second.
OpenCV's YuNet model (bundled ONNX, MIT licence) finds faces, and OpenCV is installed on demand
into the data directory, probed in an isolated subprocess (#976) so native code-signature checks
never starve the main FastAPI event loop.
"""
from __future__ import annotations

import logging
import shutil  # noqa: F401 - monkeypatched by install tests
import subprocess  # noqa: F401 - monkeypatched by subprocess/probe tests
import threading
from pathlib import Path
from typing import Any

from backend.services.studio.framing_parts.detection import (  # noqa: F401
    CUT_MARGIN,
    CUT_THRESHOLD,
    DISSOLVE_DRIFT,
    DISSOLVE_STEP,
    DISSOLVE_WINDOW,
    EDGE_FACE,
    FRAME_WIDTH,
    FRONTAL_EYE_MIN,
    LONG_SHOT,
    MAX_FACE,
    MAX_SHOTS,
    MIN_FACE,
    MIN_SCORE,
    MIN_SHOT,
    MOTION_THRESHOLD,
    NOSE_OPEN,
    NOSE_OUTSIDE,
    OPEN_EYE,
    PAIR_GAP,
    PERSON_MIN,
    SAMPLE_INTERVAL,
    TAIL_SHOT,
    TRACK_SCORE,
    WIDE_SCORE,
    _box_parts,
    _detector,
    _dissolve_cuts,
    _frontal_in_pair,
    _grab_shot,
    _hard_cuts,
    _model_bytes,
    _mouth_motion,
    _observe_pair,
    _person_box,
    _pixel_distance,
    _read_bgr_image,
    _reliable_box,
    _speaker_center,
    create_detector,
    detect_cuts,
    dissolve_times,
    frame_shot,
    is_frontal,
    sample_offsets,
    split_shots,
)
from backend.services.studio.framing_parts.geometry import (  # noqa: F401
    _EDGE_TOUCH,
    CUT_EDGE,
    MIN_HOLD,
    MIN_JUMP,
    crop_expression,
    crop_x_for_center,
    crop_x_for_subject,
    fit_ratio,
    fit_spans,
    layout_filter,
    merge_points,
    on_cut_frames,
    segment_track,
    window_fraction,
)
from backend.services.studio.framing_parts.pipeline import (  # noqa: F401
    _run_worker_subprocess,
    _scan_speakers_in_process,
    _scan_speakers_subprocess,
    auto_frame,
    export_framing_track,
    scan_speakers,
)
from backend.services.studio.framing_parts.runtime import (  # noqa: F401
    _clear_failure,
    _cv2_candidate_present,
    _cv2_major_version,
    _data_dir,
    _do_install,
    _fail,
    _failure_path,
    _probe_cv2_subprocess,
    _purge_modules,
    _remember_failure,
    _run,
    _runtime_has_unsupported_cv2_dist,
    _set_state,
    cancel_install,
    cooldown_remaining,
    ensure_on_path,
    get_install_dir,
    get_status,
    is_installed,
    is_supported_cv2,
    load_cv2,
    probe_cv2,
    reset_cv2_cache,
    start_install,
    unavailable_reason,
)
from backend.services.studio.framing_parts.shot_state import (  # noqa: F401
    ShotFramingState,
    classify_shot_state,
)
from backend.services.studio.framing_parts.speaker_tracking import (  # noqa: F401
    _EXPLICIT_SPEAKER,
    _NAME,
    _STOP_NAMES,
    CLUSTER_RADIUS,
    MIN_SEGMENT,
    PAN_EASE,
    REVERSAL_GAP,
    _absorb_short,
    _as_seconds,
    _body,
    _caption_text,
    _center_for,
    _dominant_talker,
    _entry_bounds,
    _explicit_name,
    _fits,
    _fold_rolls,
    _placed_crop,
    _points_from_votes,
    _rolls,
    _same_vote,
    _shot_has_subject,
    _span,
    _stabilize,
    _steady,
    _subject_for_center,
    _track_face,
    _unique_talker,
    _vote_x,
    _with_ease,
    bind_speakers,
    cues_from_entries,
    frame_observed,
    speaker_at,
)

logger = logging.getLogger(__name__)

PACKAGES = ["opencv-python-headless>=4.10,<5"]
MAX_CV2_MAJOR = 4  # OpenCV 5.0+ breaks PP-HumanSeg ONNX mask alignment
MODEL = Path(__file__).resolve().parents[2] / "assets" / "models" / "face_detection_yunet_2023mar.onnx"
IMPORT_NAME = "cv2"

# Shared runtime & detector state kept on the facade so monkeypatches on `framing.*`
# automatically propagate into every `framing_parts/*` module.
_UNSET = object()
_cv2: Any = _UNSET
_cv2_probe: bool | None = None
_cv2_error = ""
_cv2_lock = threading.Lock()
_CV2_PROBE_TIMEOUT_SECONDS = 60.0
_CV2_PROBE_CODE = (
    "import json, os, sys; "
    "d = sys.argv[1]; "
    "max_major = int(sys.argv[2]); "
    "d and sys.path.insert(0, d); "
    "os.environ.setdefault('OPENCV_LOG_LEVEL', 'ERROR'); "
    "import cv2, numpy; "
    "ver = str(getattr(cv2, '__version__', '') or '').strip(); "
    "head = ver.split('.', 1)[0]; "
    "ok = head.isdigit() and int(head) <= max_major; "
    "print(json.dumps({'ok': ok, 'version': ver})); "
    "sys.exit(0 if ok else 2)"
)
_LOAD_CV2_ORIG = load_cv2

_state_lock = threading.Lock()
_state: dict[str, Any] = {"status": "unknown", "progress": 0, "message": ""}
_install_owner_tid: int | None = None
# 自动安装失败后的冷却：这段时间里竖屏任务不再自动重装，直接用完整画面；设置页点“重新安装”不受限。
AUTO_RETRY_COOLDOWN_SECONDS = 30 * 60

_detectors: dict[tuple[int, int, float], Any] = {}
_detector_lock = threading.Lock()
_model_bytes_cache: tuple[tuple[str, int, int], bytes] | None = None

_FRAMING_WORKER_SCRIPT = Path(__file__).with_name("framing_worker.py")
_DETECT_CUTS_ORIG = detect_cuts
_GRAB_SHOT_ORIG = _grab_shot
_OBSERVE_PAIR_ORIG = _observe_pair
