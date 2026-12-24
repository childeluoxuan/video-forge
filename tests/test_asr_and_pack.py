"""Tests for pluggable ASR (SRT import, silence guard, caching) and transcript packing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_forge.asr.base import extract_audio_wav, peak_dbfs
from video_forge.pack import join_tokens, pack_transcripts
from video_forge.schema import resolve_transcript_path
from video_forge.subtitles import build_master_srt
from video_forge.transcribe import transcribe_batch, transcribe_one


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


def test_same_stem_batch_cache_and_edl_aliases(tmp_path: Path) -> None:
    edit = tmp_path / "edit"
    tr_dir = edit / "transcripts"
    tr_dir.mkdir(parents=True)
    legacy = tr_dir / "clip.track1.json"
    legacy.write_text("{}", encoding="utf-8")
    cue = "1\n00:00:00,100 --> 00:00:00,600\n"
    (tmp_path / "clip.srt").write_text(cue + "shared\n", encoding="utf-8")
    for name, text in [("clip.mov", "first"), ("clip.mp4", "second")]:
        (tmp_path / name).touch()
        (tmp_path / f"{name}.srt").write_text(cue + text + "\n", encoding="utf-8")

    outputs = transcribe_batch(tmp_path, edit, provider_name="srt", audio_track=1, workers=2)
    assert [p.name for p in outputs] == ["clip.mov.track1.json", "clip.mp4.track1.json"]
    assert legacy.read_text(encoding="utf-8") == "{}"
    # Cache hits must work without an ASR provider for both entry points.
    assert transcribe_batch(tmp_path, edit, provider_name="unused", audio_track=1) == outputs
    assert transcribe_one(tmp_path / "clip.mp4", edit, provider_name="unused", audio_track=1) == outputs[1]

    edl = {
        "audio_track": 1,
        "sources": {"a": "../clip.mp4", "b": "../clip.mov"},
        "ranges": [{"source": key, "start": 0, "end": 1} for key in ("a", "b")],
    }
    output, _ = build_master_srt(edl, edit, edit / "master.srt")
    content = output.read_text(encoding="utf-8")
    assert content.index("SECOND") < content.index("FIRST")
    assert "SHARED" not in content

    (tmp_path / "clip.mov").unlink()
    assert transcribe_one(tmp_path / "clip.mp4", edit, provider_name="unused", audio_track=1) == outputs[1]


def test_single_file_and_partial_batch_use_same_keys(tmp_path: Path) -> None:
    edit = tmp_path / "edit"
    for name in ("clip.mp4", "clip.mov", "other.mp4"):
        (tmp_path / name).touch()
    cue = "1\n00:00:00,100 --> 00:00:00,600\nshared\n"
    for name in ("clip.srt", "other.srt"):
        (tmp_path / name).write_text(cue, encoding="utf-8")
    first = transcribe_one(tmp_path / "clip.mp4", edit, provider_name="srt")
    assert first.name == "clip.mp4.json"
    for force in (False, True):
        results = transcribe_batch(tmp_path, edit, provider_name="srt", force=force)
        assert {p.name for p in results} == {"clip.mp4.json", "clip.mov.json", "other.json"}


def test_shared_edit_dir_never_reuses_another_folders_source(tmp_path: Path) -> None:
    edit = tmp_path / "edit"
    for folder in ("a", "b"):
        parent = tmp_path / folder
        parent.mkdir()
        (parent / "clip.mov").touch()
        (parent / "clip.srt").write_text("1\n00:00:00,100 --> 00:00:00,500\nhello\n", encoding="utf-8")
    cached = transcribe_one(tmp_path / "a/clip.mov", edit, provider_name="srt")
    original = cached.read_bytes()
    for force in (False, True):
        with pytest.raises(ValueError, match="separate --edit-dir"):
            transcribe_batch(tmp_path / "b", edit, provider_name="srt", force=force)
    assert cached.read_bytes() == original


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
