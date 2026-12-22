# Contributing to `video-forge`

Thank you for your interest in contributing to `video-forge`!

## Development Setup

```bash
git clone https://github.com/childeluoxuan/video-forge
cd video-forge
uv sync --extra dev
uv run pytest -v
uv run ruff check src tests
```

Make sure `ffmpeg` and `ffprobe` are installed on your `PATH`.

## Adding a New ASR Provider

`video-forge` uses a pluggable word-level ASR interface so any speech-to-text engine can be added in ~30 lines:

1. Create `src/video_forge/asr/<your_provider>.py` subclassing `ASRProvider` from `video_forge.asr.base`.
2. Implement `transcribe_audio(audio_path, *, language, num_speakers, audio_track, source_video)` and return `make_transcript_payload(...)` from `video_forge.schema`.
3. Register the provider name in `src/video_forge/asr/__init__.py` (`PROVIDER_NAMES` and `get_provider`).
4. Add unit tests in `tests/test_asr_and_pack.py`.

## Pull Request Checklist

- [ ] Works across Windows (PowerShell), macOS, and Linux (no raw unescaped FFmpeg paths or hardcoded macOS-only fonts)
- [ ] `uv run ruff check src tests` passes with zero errors
- [ ] `uv run pytest -v` passes
- [ ] `SKILL.md` and `README*.md` remain synchronized with any CLI or EDL changes
