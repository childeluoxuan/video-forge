"""Tests for pluggable ASR (SRT import, silence guard, caching) and transcript packing."""

from __future__ import annotations

import json
from pathlib import Path

from video_forge.asr.base import extract_audio_wav, peak_dbfs
from video_forge.pack import join_tokens, pack_transcripts
from video_forge.schema import resolve_transcript_path
from video_forge.transcribe import transcribe_one


def test_srt_import_cjk_and_pack(sample_media_dir: Path, tmp_path: Path) -> None:
    edit_dir = tmp_path / "edit"
    srt_file = tmp_path / "demo.srt"
    srt_file.write_text(
        "1\n00:00:00,200 --> 00:00:01,800\n大家好，欢迎使用 video-forge！\n\n"
        "2\n00:00:02,600 --> 00:00:03,800\n这是一个跨平台剪辑工具。\n",
        encoding="utf-8",
    )

    out_json = transcribe_one(
        sample_media_dir / "clip_a.mp4",
        edit_dir,
        provider_name="srt",
        srt_path=srt_file,
        audio_track=1,
        verbose=False,
    )
    assert out_json.name == "clip_a.track1.json"

    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["provider"] == "srt"
    assert data["language"] == "zh"
    assert len(data["words"]) > 5

    # Multi-track transcript lookup should resolve track1 automatically even if track is omitted
    assert resolve_transcript_path(edit_dir, "clip_a", audio_track=1) == out_json
    assert resolve_transcript_path(edit_dir, "clip_a", audio_track=0) is None
    assert resolve_transcript_path(edit_dir, "clip_a", audio_track=2) is None
    assert resolve_transcript_path(edit_dir, "clip_a") == out_json

    packed = pack_transcripts(edit_dir, silence_threshold=0.5)
    text = packed.read_text(encoding="utf-8")
    assert "大家好，欢迎使用 video-forge！" in text
    assert "这是一个跨平台剪辑工具。" in text


def test_join_tokens_cjk_and_mixed() -> None:
    assert join_tokens(["你", "好", "，", "世", "界", "！"]) == "你好，世界！"
    assert join_tokens(["Hello", "world", "!"]) == "Hello world!"
    assert join_tokens(["使用", "FFmpeg", "渲染", "1080p", "视频"]) == "使用 FFmpeg 渲染 1080p 视频"


def test_silence_guard_detects_silent_obs_track(sample_media_dir: Path, tmp_path: Path) -> None:
    obs = sample_media_dir / "clip_obs.mp4"
    wav0 = tmp_path / "t0.wav"
    wav1 = tmp_path / "t1.wav"
    extract_audio_wav(obs, wav0, audio_track=0)
    extract_audio_wav(obs, wav1, audio_track=1)

    assert peak_dbfs(wav0) < -60.0
    assert peak_dbfs(wav1) > -20.0
