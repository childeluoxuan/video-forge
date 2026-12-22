# Attribution & Upstream Reference

`video-forge` is heavily inspired by and adapted from **[browser-use/video-use](https://github.com/browser-use/video-use)** (licensed under the MIT License).

We gratefully acknowledge the Browser Use team for pioneering the two-layer agentic video-editing paradigm ("packed word-level transcript + on-demand visual filmstrip/waveform composite") and the 12 production-correctness hard rules.

## Key Engineering Differences & Enhancements in `video-forge`

1. **First-class Windows, macOS & Linux support**: Safe FFmpeg concat/subtitle path escaping (handling Windows drive letters, backslashes, quotes, and spaces), cross-platform CJK/Latin font auto-discovery, and native PowerShell + Bash workflows.
2. **Pluggable ASR Architecture**: Decoupled from ElevenLabs Scribe via a unified word-level transcript schema supporting:
   - Local offline `faster-whisper`
   - OpenAI-compatible Speech-to-Text APIs (OpenAI, Groq, SiliconFlow, local Whisper servers)
   - ElevenLabs Scribe (diarization + audio events)
   - Local `.srt`/`.vtt` import & offline testing
3. **CJK / Chinese & Multilingual First-class Support**: CJK-aware subtitle chunking (character-width budgets instead of space-delimited 2-word uppercase), punctuation-aware wrapping, automatic CJK font resolution, and orientation-aware safe-zone `MarginV` (portrait vs. landscape).
4. **Bug Fixes & Pipeline Hardening**:
   - Fixed multi-track (`--audio-track N`) transcript lookup mismatch during subtitle generation.
   - Implemented full-project `timeline --edl` overview mode.
   - Removed unused heavy dependencies (`librosa`, `matplotlib`) from core installs.
   - Added automated `evaluate` self-check command (cut-boundary snapshots + `ebur128` loudness + duration validation).
   - Unified `video-forge` / `vf` CLI and synchronized docs with actual implementation.
