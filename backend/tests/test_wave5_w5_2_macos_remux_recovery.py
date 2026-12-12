"""Wave 5 (W5-2): macOS .app Resources/ffmpeg discovery and yt-dlp remux -> mkv -> single-stream fallback."""

from pathlib import Path

import pytest
import yt_dlp

from backend.pipeline.failures import PipelineFailure
from backend.utils import download_recovery, ffmpeg_utils


def test_w5_2_bundled_candidates_matches_macos_capitalized_resources_dir() -> None:
    exe = "/Applications/AutoClip.app/Contents/Resources/python/bin/python3"
    candidates = ffmpeg_utils.bundled_candidates("ffmpeg", executable=exe, platform_name="posix")
    expected = Path("/Applications/AutoClip.app/Contents/Resources/ffmpeg/ffmpeg")
    assert expected in candidates


def test_w5_2_download_with_recovery_falls_back_from_mp4_merge_to_mkv(monkeypatch) -> None:
    seen_opts: list[dict] = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = dict(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, _urls):
            seen_opts.append(dict(self.opts))
            if len(seen_opts) == 1:
                raise yt_dlp.utils.DownloadError("ERROR: Postprocessing: Error merging formats with ffmpeg")
            return 0

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    rc = download_recovery.download_with_recovery(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        {"format": "bestvideo[height<=1080]+bestaudio/best", "merge_output_format": "mp4"},
    )
    assert rc == 0
    assert len(seen_opts) == 2
    assert seen_opts[0].get("merge_output_format") == "mp4"
    assert seen_opts[1].get("merge_output_format") == "mkv"


def test_w5_2_download_with_recovery_falls_back_to_single_stream_when_mux_keeps_failing(monkeypatch) -> None:
    seen_opts: list[dict] = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = dict(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, _urls):
            seen_opts.append(dict(self.opts))
            if len(seen_opts) <= 2:
                raise yt_dlp.utils.DownloadError("ERROR: You have requested merging of multiple formats but ffmpeg is not installed")
            return 0

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    rc = download_recovery.download_with_recovery(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        {
            "format": "bestvideo[height<=1080]+bestaudio/best",
            "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoRemuxer"}],
        },
    )
    assert rc == 0
    assert len(seen_opts) == 3
    assert seen_opts[1].get("merge_output_format") == "mkv"
    assert "merge_output_format" not in seen_opts[2]
    assert "postprocessors" not in seen_opts[2]
    assert seen_opts[2].get("format") == download_recovery._REMUX_SINGLE_STREAM_FORMAT


def test_w5_2_download_with_recovery_still_raises_frame_extract_failed_if_all_fallbacks_fail(monkeypatch) -> None:
    class AlwaysFailYDL:
        def __init__(self, _opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, _urls):
            raise yt_dlp.utils.DownloadError("ERROR: ffmpeg exited with code 1 while merging formats")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", AlwaysFailYDL)
    with pytest.raises(PipelineFailure) as exc_info:
        download_recovery.download_with_recovery(
            "https://www.bilibili.com/video/BV1test",
            {"format": "bestvideo+bestaudio", "merge_output_format": "mp4"},
        )
    assert exc_info.value.code == "frame_extract_failed"
