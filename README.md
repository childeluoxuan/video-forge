# video-forge

**Cross-platform, multilingual, pluggable-ASR agentic video editing toolkit & skill.**

[中文文档](./README_CN.md) | [Install Guide](./INSTALL.md) | [Agent Skill (`SKILL.md`)](./SKILL.md) | [Attribution (`NOTICE.md`)](./NOTICE.md)

> **Attribution:** Inspired by and adapted from [browser-use/video-use](https://github.com/browser-use/video-use) (MIT License). `video-forge` preserves the core two-layer editing paradigm (word-level packed transcript + on-demand filmstrip/waveform inspection) while re-engineering the toolkit for **Windows/macOS/Linux compatibility**, **CJK/multilingual workflows**, **pluggable local & cloud ASR**, and **production reliability**.

---

## Why `video-forge`?

Instead of feeding tens of thousands of raw video frames into an LLM, `video-forge` gives coding agents (Claude Code, Codex, Antigravity, Hermes, etc.) a **deterministic, token-efficient editing toolchain**:

1. **Layer 1 (Always loaded):** Word-level transcript packed into a ~12KB `takes_packed.md` with phrase boundaries and speaker tags.
2. **Layer 2 (On demand):** `vf timeline` renders a filmstrip + RMS waveform + word-label + silence-band PNG only at decision points and cut boundaries.

```text
Raw Footage -> Transcribe (Pluggable ASR) -> Pack -> Agent Strategy & EDL -> Render -> Automated Self-Eval
```

## Key Upgrades & Features

- **First-class Windows, macOS & Linux Support**
  - Safe FFmpeg filter path escaping (`C:\path\sub.srt` -> `C\:/path/sub.srt`) and POSIX-normalized concat demuxer lists.
  - Automatic cross-platform CJK & Latin font discovery (`Microsoft YaHei`, `PingFang SC`, `Noto Sans CJK SC`, `Consolas`, `Menlo`, `DejaVu Sans`).
- **Pluggable ASR Architecture** (unified word-level JSON schema)
  - `faster-whisper`: 100% local offline transcription with VAD & word timestamps (`uv sync --extra local-asr`).
  - `openai`: Any OpenAI-compatible Speech-to-Text API (**OpenAI**, **Groq**, **SiliconFlow**, or self-hosted Whisper servers).
  - `elevenlabs`: ElevenLabs Scribe with speaker diarization & audio events.
  - `srt`: Zero-cost import from existing `.srt` / `.vtt` files.
- **Multilingual & CJK-Native Subtitles**
  - Auto-detects CJK vs. Latin text: character-width chunking and natural casing for Chinese/Japanese/Korean; 2–3 word punchy chunks for English.
  - Orientation-aware safe zones: `MarginV=85` for vertical video (`9:16`, clearing Shorts/Reels/TikTok/Douyin UI) and `MarginV=28` for landscape (`16:9`).
- **Engineering-Hardened Render Pipeline**
  - Auto HDR (PQ/HLG) -> Rec.709 SDR tone mapping.
  - Uniform target canvas (`scale + pad + setsar=1`, configurable via `--resolution` or EDL) so mixing 16:9, 9:16, 4:3, and 4K sources never breaks lossless concat.
  - Rotation-aware scaling & uniform rational FPS (`30000/1001`, `30`, `24`, etc.).
  - Multi-track (`--audio-track N`) support for transcription, rendering, and subtitle lookup (OBS-friendly).
  - Data-driven `±8%` bounded auto color grading (`signalstats`, 8-bit & 10-bit normalized).
  - 30ms segment audio fades, PTS-shifted overlays (with optional `x`/`y`/`scale`), subtitles burned LAST, optional **BGM mixing with speech sidechain auto-ducking**, and two-pass `-14 LUFS` loudness normalization.
- **Agent Workflow & Visual QC**
  - `vf init <videos_dir>` inventories all footage (flagging mixed resolutions/FPS, HDR, multi-track) and scaffolds `edit/project.md`.
  - `vf scan <edit_dir>` pre-scans transcripts for EN/CJK filler words and long silences.
  - `vf timeline --edl edit/edl.json` generates a full-project visual timeline overview PNG.
  - `vf eval final.mp4 --edl edit/edl.json` captures cut-boundary PNGs, measures `ebur128` loudness/true peak, checks duration drift, and generates both `eval_report.json` and a dark-mode **`eval_report.html`** report.
- **Lean Core Dependencies**
  - Only `numpy`, `pillow`, and `requests` in core installs (removed unused `librosa` and `matplotlib`).

## Quick Start

```bash
# 1. Install
git clone https://github.com/childeluoxuan/video-forge
cd video-forge
uv sync                        # or: uv sync --extra local-asr
uv tool install -e .           # installs `video-forge` and `vf` globally

# 2. Check environment
vf doctor

# 3. Run the pipeline
vf transcribe ./raw_footage --provider faster-whisper --language zh
vf pack ./raw_footage/edit
vf timeline --edl ./raw_footage/edit/edl.json
vf render ./raw_footage/edit/edl.json -o ./raw_footage/edit/final.mp4 --build-subtitles
vf eval ./raw_footage/edit/final.mp4 --edl ./raw_footage/edit/edl.json
```

## Transcript matching

Generated captions follow the range's `audio_track`, then the EDL setting, defaulting to track 0. If the matching transcript is missing, the renderer warns and leaves that range uncaptioned.

For `clip.mov` and `clip.mp4` in one folder, use `clip.mov.srt` and `clip.mp4.srt` for separate captions. The importer prefers these over `clip.srt`. Their caches are `clip.mov.json` and `clip.mp4.json` (append `.trackN` before `.json` for other tracks). Run `vf transcribe` again for previously ambiguous files. New caches record their source, so use separate edit directories for identical filenames in different folders.

## Development & Testing

```bash
uv sync --extra dev
uv run pytest -v
```

## License

MIT License — see [LICENSE](./LICENSE) and [NOTICE.md](./NOTICE.md).
