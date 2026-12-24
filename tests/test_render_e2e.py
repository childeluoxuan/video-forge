"""End-to-end FFmpeg render + overlay + CJK/EN subtitle burn + loudnorm + self-eval test."""

from __future__ import annotations

import json
from pathlib import Path

from video_forge.cli import main as cli_main
from video_forge.evaluate import evaluate_render
from video_forge.platform_utils import probe_video
from video_forge.render import render_edl


def test_full_e2e_render_and_eval(sample_media_dir: Path, tmp_path: Path) -> None:
    # Exercise both concat and the two levels of FFmpeg filtergraph escaping.
    edit_dir = tmp_path / "director's [cut], version; 2"
    tr_dir = edit_dir / "transcripts"
    tr_dir.mkdir(parents=True)

    # Cached transcripts (Chinese + English)
    (tr_dir / "clip_a.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "provider": "srt",
                "language": "zh",
                "words": [
                    {"text": "欢迎使用", "start": 0.6, "end": 1.2, "type": "word"},
                    {"text": "video-forge", "start": 1.2, "end": 1.9, "type": "word"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (tr_dir / "clip_b.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "provider": "srt",
                "language": "en",
                "words": [
                    {"text": "Clean", "start": 0.4, "end": 0.8, "type": "word"},
                    {"text": "cut!", "start": 0.8, "end": 1.3, "type": "word"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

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
                    {"source": "clip_a", "start": 0.5, "end": 2.5, "beat": "HOOK"},
                    {"source": "clip_b", "start": 0.2, "end": 1.7, "beat": "OUTRO"},
                ],
                "grade": "auto",
                "overlays": [
                    {
                        "file": str(sample_media_dir / "overlay.mp4"),
                        "start_in_output": 0.5,
                        "duration": 1.0,
                        "x": 40,
                        "y": 40,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    out_mp4 = edit_dir / "final.mp4"
    render_edl(
        edl_path,
        out_mp4,
        draft=True,  # fast 720p for CI speed while exercising every pipeline stage
        build_subtitles=True,
    )

    assert out_mp4.is_file()
    info = probe_video(out_mp4)
    assert info.displayed_width == 1280
    assert info.displayed_height == 720
    assert info.fps == "30/1"
    # Expected duration = 2.0 + 1.5 = 3.5s
    assert abs(info.duration - 3.5) < 0.35

    report = evaluate_render(out_mp4, edl_path)
    assert report["passed"] is True, f"Unexpected eval warnings: {report['warnings']}"
    assert len(report["snapshots"]) >= 3
    assert (edit_dir / "verify" / "eval" / "eval_report.json").is_file()


def test_render_without_matching_captions(sample_media_dir: Path, tmp_path: Path) -> None:
    tr_dir = tmp_path / "transcripts"
    tr_dir.mkdir()
    data = {"audio_track": 1, "words": [{"text": "wrong", "start": 0.1, "end": 0.5}]}
    (tr_dir / "clip_obs.track1.json").write_text(json.dumps(data), encoding="utf-8")
    edl = {
        "sources": {"clip_obs": str(sample_media_dir / "clip_obs.mp4")},
        "ranges": [{"source": "clip_obs", "start": 0, "end": 0.7}],
    }
    path = tmp_path / "edl.json"
    path.write_text(json.dumps(edl), encoding="utf-8")
    out = render_edl(path, tmp_path / "result.mp4", draft=True, build_subtitles=True, no_loudnorm=True)
    assert (tmp_path / "master.srt").read_bytes() == b""
    assert probe_video(out).duration > 0.5


def test_cli_doctor_and_probe(sample_media_dir: Path, capsys) -> None:
    cli_main(["doctor"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["ffmpeg"] != "MISSING"
    assert data["ffprobe"] != "MISSING"

    cli_main(["probe", str(sample_media_dir / "clip_a.mp4")])
    probe_out = json.loads(capsys.readouterr().out)
    assert probe_out["displayed_width"] == 640
