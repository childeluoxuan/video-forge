"""Tests for multilingual (CJK + Latin) subtitle chunking, orientation safe zones, and SRT offsets."""

from __future__ import annotations

import json
from pathlib import Path

from video_forge.subtitles import build_master_srt, build_subtitle_force_style, chunk_words


def test_latin_chunk_words_splits_on_pause_and_avoids_flash() -> None:
    words = [
        {"text": "What", "start": 0.0, "end": 0.12, "type": "word"},
        {"text": "a", "start": 0.12, "end": 0.20, "type": "word"},
        {"text": "tool", "start": 0.20, "end": 0.50, "type": "word"},
        # Pause >= 0.3s
        {"text": "Really", "start": 0.90, "end": 1.20, "type": "word"},
        {"text": "fast.", "start": 1.20, "end": 1.50, "type": "word"},
    ]
    chunks = chunk_words(words, style="bold-overlay")
    assert len(chunks) == 2
    assert [w["text"] for w in chunks[0]] == ["What", "a", "tool"]
    assert [w["text"] for w in chunks[1]] == ["Really", "fast."]


def test_cjk_chunk_words_respects_punctuation_and_char_budget() -> None:
    chars = list("今天我们来测试中文字幕自动断句，效果应该非常自然。")
    words = [
        {"text": ch, "start": i * 0.12, "end": (i + 1) * 0.12, "type": "word"}
        for i, ch in enumerate(chars)
    ]
    chunks = chunk_words(words, style="auto")
    assert len(chunks) >= 2
    # Should split cleanly on comma rather than merging whole sentence
    joined = ["".join(w["text"] for w in c) for c in chunks]
    assert any("效果应该非常自然。" in j for j in joined)


def test_orientation_aware_margin_v() -> None:
    portrait_style = build_subtitle_force_style(is_portrait=True, prefer_cjk=True)
    landscape_style = build_subtitle_force_style(is_portrait=False, prefer_cjk=True)
    assert "MarginV=85" in portrait_style
    assert "MarginV=28" in landscape_style


def test_build_master_srt_multi_track_and_offsets(tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    tr_dir = edit_dir / "transcripts"
    tr_dir.mkdir(parents=True)

    # Track 1 transcript (OBS mic track)
    tr_data = {
        "schema_version": 1,
        "provider": "srt",
        "language": "zh",
        "words": [
            {"text": "第一段", "start": 1.0, "end": 1.5, "type": "word"},
            {"text": "测试", "start": 1.5, "end": 2.0, "type": "word"},
            {"text": "第二段", "start": 3.0, "end": 3.6, "type": "word"},
        ],
    }
    (tr_dir / "clip_obs.track1.json").write_text(
        json.dumps(tr_data, ensure_ascii=False), encoding="utf-8"
    )

    edl = {
        "version": 1,
        "audio_track": 1,
        "sources": {"clip_obs": "../clip_obs.mp4"},
        "ranges": [
            {"source": "clip_obs", "start": 1.0, "end": 2.2},  # output 0.0 -> 1.2
            {"source": "clip_obs", "start": 3.0, "end": 3.8},  # output 1.2 -> 2.0
        ],
    }

    srt_out, has_cjk = build_master_srt(edl, edit_dir, edit_dir / "master.srt")
    assert has_cjk is True
    content = srt_out.read_text(encoding="utf-8")
    assert "第一段测试" in content
    assert "第二段" in content
    # Second segment starts at output 1.200s
    assert "00:00:01,200 -->" in content


def test_missing_or_mislabeled_track_skips_only_its_own_segment(tmp_path: Path) -> None:
    tr_dir = tmp_path / "transcripts"
    tr_dir.mkdir()
    data = {"audio_track": 0, "words": [{"text": "hello", "start": 0.1, "end": 0.7}]}
    for name in ("obs.json", "obs.track2.json"):
        (tr_dir / name).write_text(json.dumps(data), encoding="utf-8")
    segment = {"source": "obs", "start": 0, "end": 1}
    edl = {
        "audio_track": 1,
        "sources": {"obs": "../obs.mp4"},
        "ranges": [segment, dict(segment, audio_track=2), dict(segment, audio_track=0)],
    }
    output, _ = build_master_srt(edl, tmp_path, tmp_path / "master.srt")
    content = output.read_text(encoding="utf-8")
    assert content.count("HELLO") == 1
    assert "00:00:02,100 --> 00:00:02,700" in content
