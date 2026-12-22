# Installing `video-forge`

`video-forge` works natively on **Windows (PowerShell)**, **macOS**, and **Linux**.

## 1. Prerequisites

- **Python 3.10+** (recommended via [`uv`](https://docs.astral.sh/uv/))
- **FFmpeg & FFprobe** on `PATH`

### Install FFmpeg

- **Windows (winget)**:
  ```powershell
  winget install Gyan.FFmpeg
  ```
- **macOS (Homebrew)**:
  ```bash
  brew install ffmpeg
  ```
- **Ubuntu / Debian**:
  ```bash
  sudo apt-get update && sudo apt-get install -y ffmpeg fonts-noto-cjk
  ```

## 2. Clone & Install `video-forge`

```bash
git clone https://github.com/childeluoxuan/video-forge
cd video-forge

# Core install (lightweight: requests, pillow, numpy)
uv sync

# Optional: add local offline ASR (faster-whisper)
uv sync --extra local-asr
```

Or install globally as a CLI tool with `uv`:

```bash
uv tool install -e .
# Now `video-forge` and `vf` are available in any directory!
```

## 3. Configure an ASR Backend (Pick Any One)

Copy `.env.example` to `.env` and fill in your preferred option:

1. **Local Offline (`faster-whisper`)** — Free, private, great for Chinese & English:
   - Run `uv sync --extra local-asr`
   - Optionally set `FASTER_WHISPER_MODEL=small` (or `large-v3-turbo` on GPU) in `.env`.
2. **OpenAI-Compatible API** (OpenAI / Groq / SiliconFlow / local Whisper server):
   - Set `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_ASR_MODEL` in `.env`.
3. **ElevenLabs Scribe** (best speaker diarization & `(laughter)` audio event tags):
   - Set `ELEVENLABS_API_KEY` in `.env`.
4. **Existing `.srt` / `.vtt` files** — Zero API key, zero ML model:
   - Pass `--provider srt` (auto-reads `<video>.srt` or `--srt <file>`).

## 4. Register as an Agent Skill

- **Windows (PowerShell)** — link or copy `SKILL.md` into your agent's skills folder:
  ```powershell
  # Claude Code / Codex / Antigravity
  New-Item -ItemType Directory -Force "$HOME\.agents\skills\video-forge"
  Copy-Item ".\SKILL.md" "$HOME\.agents\skills\video-forge\SKILL.md"
  ```
- **macOS / Linux**:
  ```bash
  mkdir -p ~/.claude/skills
  ln -sfn "$(pwd)" ~/.claude/skills/video-forge
  ```

## 5. Verify Installation

```bash
vf doctor
```

Confirm `ffmpeg`, `ffprobe`, fonts, and at least one ASR backend show as ready.
