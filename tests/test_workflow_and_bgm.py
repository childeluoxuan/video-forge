"""Tests for mixed-aspect-ratio concat, BGM auto-ducking, HTML QC report, vf init, and vf scan."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from video_forge.evaluate import evaluate_render
from video_forge.platform_utils import probe_video
from video_forge.render import render_edl
from video_forge.workflow import init_project, scan_transcripts


def test_mixed_aspect_concat_and_bgm_ducking(sample_media_dir: Path, tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    edit_dir.mkdir(parents=True)

    # Generate a tiny synthetic BGM WAV (220Hz sine, 4s)
    bgm = tmp_path / "bgm.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4",
            str(bgm),
        ],
        check=True,
    )

    # Mix 640x360@30fps landscape clip_a + 360x640@24fps portrait clip_portrait into 1280x720
    edl_path = edit_dir / "edl.json"
    edl_path.write_text(
        json.dumps(
            {
                "version": 1,
                "resolution": "1280x720",
                "sources": {
                    "land": str(sample_media_dir / "clip_a.mp4"),
                    "port": str(sample_media_dir / "clip_portrait.mp4"),
                },
                "ranges": [
                    {"source": "land", "start": 0.2, "end": 1.7, "beat": "LANDSCAPE"},
                    {"source": "port", "start": 0.2, "end": 1.7, "beat": "PORTRAIT"},
                ],
                "grade": "none",
                "music": {
                    "file": str(bgm),
                    "volume_db": -16.0,
                    "ducking": True,
                    "fade_in": 0.3,
                    "fade_out": 0.4,
                    "loop": True,
                },
            }
        ),
        encoding="utf-8",
    )

    out_mp4 = edit_dir / "mixed_bgm.mp4"
    render_edl(edl_path, out_mp4, draft=True, no_subtitles=True)

    assert out_mp4.is_file()
    info = probe_video(out_mp4)
    assert info.displayed_width == 1280
    assert info.displayed_height == 720
    assert abs(info.duration - 3.0) < 0.35

    report = evaluate_render(out_mp4, edl_path, write_html=True)
    assert report["passed"] is True, f"Eval warnings: {report['warnings']}"
    html_path = Path(report["html_report"])
    assert html_path.is_file()
    html_text = html_path.read_text(encoding="utf-8")
    assert "video-forge Self-Eval Report" in html_text
    assert "00_edl_overview.png" in html_text


def test_init_project_and_scan_transcripts(sample_media_dir: Path, tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    inv = init_project(sample_media_dir, edit_dir=edit_dir)

    assert inv["clip_count"] >= 4
    assert (edit_dir / "inventory.json").is_file()
    assert (edit_dir / "project.md").is_file()
    # sample_media_dir has both 640x360 and 360x640, plus 30fps and 24fps, plus OBS 2-track
    joined_notes = " ".join(inv["notes"])
    assert "Mixed resolutions" in joined_notes
    assert "Mixed frame rates" in joined_notes
    assert "Multi-track audio" in joined_notes

    # Create a transcript containing EN + CJK fillers and a 1.6s silence gap
    tr_dir = edit_dir / "transcripts"
    tr_dir.mkdir(parents=True, exist_ok=True)
    (tr_dir / "demo.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "provider": "srt",
                "language": "zh",
                "words": [
                    {"text": "嗯", "start": 0.1, "end": 0.3, "type": "word"},
                    {"text": "大家好", "start": 0.4, "end": 0.9, "type": "word"},
                    {"text": "umm", "start": 2.5, "end": 2.8, "type": "word"},
                    {"text": "开始", "start": 2.9, "end": 3.3, "type": "word"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    scan = scan_transcripts(edit_dir, silence_min_s=1.0)
    assert scan["total_fillers"] == 2
    assert scan["total_long_silences"] == 1
    assert (edit_dir / "prescan.json").is_file()
