# Changelog

All notable changes to `video-forge` will be documented in this file.

## [0.1.0] - 2026-12-22

### Added
- **Cross-platform foundation**: Safe FFmpeg path escaping for Windows/macOS/Linux (`subtitles`, `concat`, `signalstats`), automatic CJK/Latin font discovery, and unified `ffprobe` metadata inspection.
- **Pluggable ASR layer**: Unified word-level transcript schema supporting `faster-whisper` (local offline), `openai` (OpenAI / Groq / SiliconFlow / self-hosted Whisper APIs), `elevenlabs` (Scribe), and `srt` (existing `.srt`/`.vtt` import), with per-track caching and `-60 dBFS` silence guard.
- **Multilingual / CJK subtitles**: Automatic CJK vs. Latin detection, character-width chunking, mixed-case preservation, and orientation-aware safe zones (`MarginV=85` portrait, `MarginV=28` landscape).
- **Hardened render pipeline**: Auto HDR->SDR tone mapping, uniform target canvas (`scale + pad + setsar=1`) for safe mixed-aspect-ratio concat, uniform rational FPS, 30ms segment audio fades, PTS-shifted overlays, optional BGM mixing with speech sidechain auto-ducking, and two-pass `-14 LUFS` loudness normalization.
- **Timeline & Self-Eval**: Range filmstrip+waveform PNG, full-project `vf timeline --edl` overview PNG, and automated `vf eval` producing `eval_report.json` + dark-mode `eval_report.html`.
- **Agent workflow helpers**: `vf doctor`, `vf init` (footage inventory + `project.md` scaffolding), and `vf scan` (EN/CJK filler & long-silence pre-scanner).
- **Upstream attribution**: Inspired by and adapted from `browser-use/video-use` (MIT).
