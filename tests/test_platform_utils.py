"""Tests for cross-platform path escaping, FPS parsing, font discovery, and ffprobe."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_forge.platform_utils import (
    contains_cjk,
    default_subtitle_font_name,
    escape_ffmpeg_filter_path,
    format_concat_entry,
    parse_fps,
    probe_video,
)


def test_escape_ffmpeg_filter_path_escapes_colons_and_quotes(tmp_path: Path) -> None:
    p = tmp_path / "my'sub,file.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
    escaped = escape_ffmpeg_filter_path(p)
    assert "\\" not in escaped.replace(r"\:", "").replace(r"\'", "").replace(r"\,", "")
    assert r"\'" in escaped
    assert r"\," in escaped
    # On Windows, drive colon like C: becomes C\:
    if len(p.resolve().drive) == 2:
        assert r"\:/" in escaped


def test_format_concat_entry_uses_posix_slashes(tmp_path: Path) -> None:
    p = tmp_path / "seg_00.mp4"
    line = format_concat_entry(p)
    assert line.startswith("file '") and line.endswith("'")
    assert "\\" not in line


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("30", "30/1"),
        ("24", "24/1"),
        ("29.97", "2997/100"),
        ("30000/1001", "30000/1001"),
        ("60/2", "30/1"),
    ],
)
def test_parse_fps_valid(raw: str, expected: str) -> None:
    assert parse_fps(raw) == expected


@pytest.mark.parametrize("bad", ["0", "-24", "abc", "30/0", "1e9", ""])
def test_parse_fps_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_fps(bad)


def test_contains_cjk_and_fonts() -> None:
    assert contains_cjk("你好世界") is True
    assert contains_cjk("Video Forge 剪辑") is True
    assert contains_cjk("Hello world 123") is False
    assert default_subtitle_font_name(prefer_cjk=True)
    assert default_subtitle_font_name(prefer_cjk=False)


def test_probe_video_landscape_and_portrait(sample_media_dir: Path) -> None:
    land = probe_video(sample_media_dir / "clip_a.mp4")
    assert land.is_portrait is False
    assert land.displayed_width == 640
    assert land.displayed_height == 360
    assert land.fps == "30/1"
    assert land.audio_tracks == 1
    assert 3.8 <= land.duration <= 4.3

    port = probe_video(sample_media_dir / "clip_portrait.mp4")
    assert port.is_portrait is True
    assert port.fps == "24/1"

    obs = probe_video(sample_media_dir / "clip_obs.mp4")
    assert obs.audio_tracks == 2
