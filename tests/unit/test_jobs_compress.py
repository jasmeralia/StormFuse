# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for CompressJob temporary pass-log handling (§5.2, §8)."""

from __future__ import annotations

from pathlib import Path

import pytest

from stormfuse.ffmpeg.encoders import EncoderChoice
from stormfuse.ffmpeg.probe import AudioStream, FileProbe, VideoStream
from stormfuse.ffmpeg.runner import ProgressEvent, RunResult
from stormfuse.jobs.compress import CompressJob


def _probe(path: Path) -> FileProbe:
    return FileProbe(
        path=path,
        video=VideoStream(codec="h264", width=1920, height=1080, pix_fmt="yuv420p", fps=30.0),
        audio=AudioStream(codec="aac", sample_rate=48000, channels=2),
        duration_sec=60.0,
        size_bytes=1,
        raw={},
    )


def _job(tmp_path: Path) -> CompressJob:
    return CompressJob(
        ffmpeg_exe=tmp_path / "ffmpeg.exe",
        ffprobe_exe=tmp_path / "ffprobe.exe",
        input_path=tmp_path / "input.mkv",
        output_path=tmp_path / "output.mp4",
        target_gb=1.0,
        encoder=EncoderChoice.LIBX264,
        two_pass=True,
    )


def test_two_pass_x264_uses_private_temp_dir_and_cleans_pass_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stormfuse.jobs.compress.tempfile.tempdir", str(tmp_path))
    job = _job(tmp_path)
    passlog_paths: list[Path] = []

    def fake_run_ffmpeg(*args: object, **kwargs: object) -> RunResult:
        ffmpeg_args = args[1]
        assert isinstance(ffmpeg_args, list)
        passlog = Path(str(ffmpeg_args[ffmpeg_args.index("-passlogfile") + 1]))
        assert passlog.parent.is_dir()
        assert passlog.parent.parent == tmp_path
        assert passlog.parent.name.startswith("stormfuse_2pass_")
        passlog_paths.append(passlog)
        Path(f"{passlog}.log").write_text("pass log", encoding="utf-8")
        Path(f"{passlog}.log.mbtree").write_text("mbtree", encoding="utf-8")
        on_progress = kwargs["on_progress"]
        assert callable(on_progress)
        on_progress(ProgressEvent(out_time_sec=30.0))
        return RunResult(argv=[], exit_code=0, duration_sec=0.01, stderr_tail="")

    monkeypatch.setattr("stormfuse.jobs.compress.run_ffmpeg", fake_run_ffmpeg)

    job._run_two_pass_x264(_probe(job.input_path), 1000)

    assert len(passlog_paths) == 2
    assert passlog_paths[0] == passlog_paths[1]
    assert list(tmp_path.iterdir()) == []


def test_two_pass_x264_cleans_private_temp_dir_when_launch_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stormfuse.jobs.compress.tempfile.tempdir", str(tmp_path))
    job = _job(tmp_path)

    def fake_run_ffmpeg(*_args: object, **_kwargs: object) -> RunResult:
        raise OSError("simulated ffmpeg launch failure")

    monkeypatch.setattr("stormfuse.jobs.compress.run_ffmpeg", fake_run_ffmpeg)

    with pytest.raises(OSError, match="simulated ffmpeg launch failure"):
        job._run_two_pass_x264(_probe(job.input_path), 1000)

    assert list(tmp_path.iterdir()) == []


def test_two_pass_x264_cleans_private_temp_dir_when_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stormfuse.jobs.compress.tempfile.tempdir", str(tmp_path))
    job = _job(tmp_path)
    calls = 0

    def fake_run_ffmpeg(*_args: object, **_kwargs: object) -> RunResult:
        nonlocal calls
        calls += 1
        job.cancel()
        return RunResult(argv=[], exit_code=255, duration_sec=0.01, stderr_tail="")

    monkeypatch.setattr("stormfuse.jobs.compress.run_ffmpeg", fake_run_ffmpeg)

    job._run_two_pass_x264(_probe(job.input_path), 1000)

    assert calls == 1
    assert list(tmp_path.iterdir()) == []
