"""Pytest fixtures generating tiny real MP4 videos via FFmpeg for deterministic testing."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def _run_ffmpeg(args: list[str]) -> None:
    res = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg fixture generation failed: {res.stderr}")


@pytest.fixture(scope="session")
def sample_media_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("media")

    # 1. Landscape 640x360 @ 30fps, 4s with 440Hz tone
    clip_a = d / "clip_a.mp4"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(clip_a),
        ]
    )

    # 2. Second landscape clip, 3s with 660Hz tone
    clip_b = d / "clip_b.mp4"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "color=c=navy:size=640x360:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(clip_b),
        ]
    )

    # 3. Portrait 360x640 @ 24fps, 2s
    clip_portrait = d / "clip_portrait.mp4"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(clip_portrait),
        ]
    )

    # 4. Multi-track OBS-style video: track 0 = silence, track 1 = 440Hz tone
    clip_multitrack = d / "clip_obs.mp4"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
            "-t", "2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(clip_multitrack),
        ]
    )

    # 5. Small overlay clip (200x100 @ 30fps, 1.5s)
    overlay = d / "overlay.mp4"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "color=c=orange:size=200x100:rate=30:duration=1.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(overlay),
        ]
    )

    return d
