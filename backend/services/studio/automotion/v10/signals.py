"""Layer 3: Multi-Signal Input Bus (`TimelineSignals`) — zero top-level numpy/cv2 imports."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import subprocess

from backend.utils.ffmpeg_utils import get_ffmpeg_path


@dataclass(frozen=True)
class FaceBox:
    t: float
    x: float  # normalized [0, 1] left
    y: float  # normalized [0, 1] top
    w: float  # normalized [0, 1] width
    h: float  # normalized [0, 1] height
    confidence: float = 1.0

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    @property
    def area(self) -> float:
        return self.w * self.h


@dataclass(frozen=True)
class AsrCue:
    start: float
    end: float
    text: str
    emphasis: bool = False
    emotion_score: float = 0.0


@dataclass(frozen=True)
class VisualEvent:
    """Extensible non-speech timeline event (gaming kills, drama reveals, movie twists)."""
    start: float
    end: float
    kind: str
    label: str = ""
    intensity: float = 1.0


@dataclass(frozen=True)
class AudioPeak:
    t: float
    rms_db: float
    is_speech_pause: bool = False


@dataclass(frozen=True)
class CameraCut:
    t: float
    source: str = "native_camera"  # 'native_camera' vs 'packaging_insert'


@dataclass
class TimelineSignals:
    duration_sec: float
    width: int
    height: int
    fps: float
    source_mean_luma: float
    asr_cues: list[AsrCue] = field(default_factory=list)
    visual_events: list[VisualEvent] = field(default_factory=list)
    audio_peaks: list[AudioPeak] = field(default_factory=list)
    face_boxes: list[FaceBox] = field(default_factory=list)
    camera_cuts: list[CameraCut] = field(default_factory=list)
    speech_pauses: list[float] = field(default_factory=list)
    sacred_face_windows: list[tuple[float, float]] = field(default_factory=list)
    has_audio: bool = True
    source_warmth_bias: float = 0.0

    @property
    def native_camera_cut_count(self) -> int:
        return sum(1 for c in self.camera_cuts if c.source == "native_camera")

    @property
    def is_single_camera_static(self) -> bool:
        cuts_per_min = self.native_camera_cut_count * 60.0 / max(1.0, self.duration_sec)
        return cuts_per_min <= 4.5

    def face_boxes_in_window(self, start: float, end: float) -> list[FaceBox]:
        return [fb for fb in self.face_boxes if start <= fb.t <= end]

    def face_box_in_window(self, start: float, end: float) -> FaceBox | None:
        in_win = self.face_boxes_in_window(start, end)
        if not in_win:
            return None
        xs = sorted(fb.x for fb in in_win)
        ys = sorted(fb.y for fb in in_win)
        ws = sorted(fb.w for fb in in_win)
        hs = sorted(fb.h for fb in in_win)
        mid = len(in_win) // 2
        return FaceBox(t=(start + end) * 0.5, x=xs[mid], y=ys[mid], w=ws[mid], h=hs[mid])

    def overlaps_sacred_window(self, start: float, end: float) -> bool:
        return any(max(start, s0) < min(end, s1) for s0, s1 in self.sacred_face_windows)

    def nearest_pause(self, t: float, max_dist_sec: float = 0.6) -> float | None:
        if not self.speech_pauses:
            return None
        best = min(self.speech_pauses, key=lambda p: abs(p - t))
        return best if abs(best - t) <= max_dist_sec else None


def extract_signals_from_video(
    video_path: Path,
    *,
    max_sec: float = 120.0,
    asr_cues: list[AsrCue] | None = None,
    visual_events: list[VisualEvent] | None = None,
) -> TimelineSignals:
    """Lazily load OpenCV & numpy to extract face boxes, native camera cuts, luma, and pauses."""
    import cv2  # noqa: PLC0415 - lazy optional runtime
    import numpy as np  # noqa: PLC0415 - lazy optional runtime

    face_cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )
    cap = cv2.VideoCapture(str(video_path))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    raw_dur = total_frames / max(1.0, fps)
    full_dur = raw_dur if raw_dur > 0 else max_sec
    sample_dur = min(full_dur, max_sec)

    step = max(1, int(round(fps / 4.0)))
    prev_hist = None
    prev_gray = None
    last_cut = -1.0
    camera_cuts: list[CameraCut] = []
    face_boxes: list[FaceBox] = []
    lumas: list[float] = []
    warmths: list[float] = []

    idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        t = idx / fps
        if t > sample_dur:
            break
        if idx % step == 0:
            small = cv2.resize(frame, (320, max(180, int(320 * h / max(1, w)))))
            sh, sw = small.shape[:2]
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            lumas.append(float(np.mean(gray)))
            warmths.append(float(np.mean(small[:, :, 2].astype(np.float32) - small[:, :, 0].astype(np.float32))))

            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
            cv2.normalize(hist, hist)
            g32 = gray.astype(np.float32)
            if prev_hist is not None:
                h_diff = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
                p_diff = float(np.mean(np.abs(g32 - prev_gray)) / 255.0)
                if (h_diff * 0.65 + p_diff * 0.35) >= 0.28 and (t - last_cut) >= 0.6 and t > 0.4:
                    camera_cuts.append(CameraCut(t=round(t, 3), source="native_camera"))
                    last_cut = t
            prev_hist = hist
            prev_gray = g32

            faces = face_cascade.detectMultiScale(
                gray, scaleFactor=1.12, minNeighbors=4, minSize=(int(sw * 0.08), int(sh * 0.08))
            )
            if len(faces) > 0:
                fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
                face_boxes.append(
                    FaceBox(
                        t=round(t, 3),
                        x=round(fx / sw, 4),
                        y=round(fy / sh, 4),
                        w=round(fw / sw, 4),
                        h=round(fh / sh, 4),
                    )
                )
        idx += 1
    cap.release()

    cmd = [
        get_ffmpeg_path(), "-v", "error", "-t", f"{sample_dur:.2f}", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=45, check=False)
    raw_pcm = proc.stdout if proc.returncode == 0 else b""
    has_audio = proc.returncode == 0 and len(raw_pcm) > 0
    audio = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0 if raw_pcm else np.zeros(16000, dtype=np.float32)
    hop = 320
    n_frames = max(1, len(audio) // hop)
    rms = np.sqrt(np.mean(audio[: n_frames * hop].reshape(n_frames, hop) ** 2, axis=1) + 1e-10)
    rms_db = 20.0 * np.log10(rms)
    floor_db = float(np.percentile(rms_db, 15))
    thresh = max(-42.0, min(-22.0, floor_db + 8.0))
    is_speech = rms_db > thresh

    speech_pauses: list[float] = []
    audio_peaks: list[AudioPeak] = []
    p85 = float(np.percentile(rms_db, 85))
    audible_peak_floor_db = max(p85, -35.0)
    for i in range(1, n_frames):
        t_cur = round(i * 0.02, 3)
        if is_speech[i] != is_speech[i - 1]:
            speech_pauses.append(t_cur)
        if (
            has_audio
            and rms_db[i] >= audible_peak_floor_db
            and (not audio_peaks or t_cur - audio_peaks[-1].t >= 0.8)
        ):
            audio_peaks.append(AudioPeak(t=t_cur, rms_db=round(float(rms_db[i]), 1)))

    sacred: list[tuple[float, float]] = []
    for cue in (asr_cues or []):
        if cue.emphasis or cue.emotion_score >= 0.7:
            sacred.append((max(0.0, cue.start - 0.3), min(full_dur, cue.end + 0.3)))
    if not sacred and audio_peaks:
        for pk in sorted(audio_peaks, key=lambda p: -p.rms_db)[:2]:
            w0, w1 = max(0.0, pk.t - 1.5), min(full_dur, pk.t + 2.0)
            if any(w0 <= fb.t <= w1 for fb in face_boxes):
                sacred.append((round(w0, 2), round(w1, 2)))

    return TimelineSignals(
        duration_sec=round(full_dur, 2),
        width=w,
        height=h,
        fps=round(fps, 2),
        source_mean_luma=round(float(np.mean(lumas)) if lumas else 110.0, 1),
        asr_cues=list(asr_cues or []),
        visual_events=list(visual_events or []),
        audio_peaks=audio_peaks,
        face_boxes=face_boxes,
        camera_cuts=camera_cuts,
        speech_pauses=speech_pauses,
        sacred_face_windows=sacred,
        has_audio=has_audio,
        source_warmth_bias=round(float(np.mean(warmths)) if warmths else 0.0, 1),
    )
