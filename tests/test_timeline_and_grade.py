"""Tests for timeline range mode, full --edl overview mode, and Windows-safe auto color grading."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from video_forge.grade import auto_grade_for_clip
from video_forge.timeline import render_edl_timeline, render_timeline


def test_auto_grade_for_clip_real_video(sample_media_dir: Path) -> None:
    flt, stats = auto_grade_for_clip(sample_media_dir / "clip_a.mp4", start=0.5, duration=2.0)
    assert 0.0 <= stats["y_mean"] <= 1.0
    assert 0.0 <= stats["sat_mean"] <= 1.0
    assert flt == "" or flt.startswith("eq=")


def test_render_timeline_range_and_edl_overview(sample_media_dir: Path, tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir(parents=True)

    # Range mode PNG
    range_png = render_timeline(
        sample_media_dir / "clip_a.mp4",
        0.5,
        2.5,
        edit_dir / "verify" / "range.png",
        n_frames=5,
    )
    assert range_png.is_file()
    with Image.open(range_png) as im:
        assert im.width >= 1600 and im.height > 400

    # Full EDL overview PNG
    edl_path = edit_dir / "edl.json"
    edl_path.write_text(
        json.dumps(
            {
                "version": 1,
                "sources": {
                    "clip_a": str(sample_media_dir / "clip_a.mp4"),
                    "clip_b": str(sample_media_dir / "clip_b.mp4"),
                },
                "ranges": [
                    {"source": "clip_a", "start": 0.5, "end": 2.5, "beat": "HOOK 开场"},
                    {"source": "clip_b", "start": 0.2, "end": 2.0, "beat": "DEMO 演示"},
                ],
                "overlays": [
                    {
                        "file": str(sample_media_dir / "overlay.mp4"),
                        "start_in_output": 0.5,
                        "duration": 1.2,
                    }
                ],
                "grade": "auto",
                "subtitles": "master.srt",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    edl_png = render_edl_timeline(edl_path, edit_dir / "verify" / "edl_overview.png")
    assert edl_png.is_file()
    with Image.open(edl_png) as im:
        assert im.width == 1800 and im.height == 380
