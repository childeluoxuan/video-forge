---
name: video-forge
description: Edit any video by conversation across Windows, macOS, and Linux. Pluggable ASR (local faster-whisper, OpenAI/Groq/SiliconFlow API, ElevenLabs Scribe, or SRT import), CJK & English subtitles, auto color grading, parallel animation overlays, and automated post-render self-evaluation.
---

# Video Forge

> Adapted from and inspired by `browser-use/video-use` (MIT), re-engineered for cross-platform reliability (Windows / macOS / Linux), multilingual/CJK editing, and pluggable ASR backends.

## Core Principles

1. **Read text first, inspect visuals on demand.** Never dump raw video frames into context. Read `takes_packed.md` as the primary editing surface and call `vf timeline` only at decision points (ambiguous pauses, retakes, cut boundaries, self-eval).
2. **Audio drives the cut, visuals validate it.** Find cut candidates from word boundaries and silence gaps (`>= 0.4s`), then verify visually when uncertain.
3. **Ask -> Confirm -> Execute -> Self-Eval -> Persist.** Never render a cut before the user approves the plain-English editing strategy.
4. **Zero content-type assumptions.** Inspect the footage (`vf probe` + `takes_packed.md`), ask tailored questions, then cut.
5. **12 Hard Rules are non-negotiable; everything else is artistic freedom.**

## 12 Hard Rules (Production Correctness)

1. **Subtitles are applied LAST** in the composite filtergraph, after all overlays.
2. **Per-segment extract -> lossless `-c copy` concat** into `base.mp4` before compositing overlays/subtitles.
3. **30ms audio fades at every segment boundary** (`afade=t=in:st=0:d=0.03` & `afade=t=out`) to eliminate cut pops.
4. **Overlays shift PTS** (`setpts=PTS-STARTPTS+T/TB`) so overlay frame 0 lands on `start_in_output`.
5. **Master SRT uses output-timeline offsets** (`word.start - seg_start + seg_offset`).
6. **Never cut mid-word.** Snap every cut edge to a word boundary from the transcript.
7. **Pad every cut edge (30–200ms)** to absorb ASR timestamp jitter.
8. **Word-level transcripts only.** Never feed coarse paragraph-only transcripts without word alignment.
9. **Cache transcripts per source & audio track.** Never re-transcribe unchanged footage unless `--force` is requested. Use the full filename for same-stem clips in one folder (e.g. `clip.mov.json` and `clip.mp4.json`). Prefer per-file sidecars such as `clip.mov.srt`. Generated captions follow the range or EDL audio track (default 0). Missing matches leave that range uncaptioned.
10. **Parallel sub-agents for multiple animations.** Spawn one sub-agent per animation slot (`edit/animations/slot_<id>/`).
11. **Confirm strategy before executing.** Present a 4–8 sentence plan and wait for user approval.
12. **Keep all session outputs inside `<videos_dir>/edit/`.** Never mutate raw footage or write session files inside the `video-forge` repo.

## Directory Layout

```text
<videos_dir>/
├── <raw source files, untouched>
└── edit/
    ├── project.md                       # persistent session memory
    ├── takes_packed.md                  # phrase-level LLM reading view
    ├── edl.json                         # declarative cut + grade + overlay + subtitle plan
    ├── transcripts/<key>[.trackN].json  # use transcript_key from inventory.json
    ├── animations/slot_<id>/            # isolated animation slot source + render.mp4
    ├── clips_graded/                    # per-segment extracts (also clips_preview / clips_draft)
    ├── master.srt                       # output-timeline subtitles
    ├── verify/                          # timeline PNGs & eval/eval_report.json
    ├── preview.mp4
    └── final.mp4
```

## CLI Quick Reference (`video-forge` / `vf`)

All commands work identically on Windows PowerShell, macOS, and Linux:

- `vf doctor` — check `ffmpeg`, `ffprobe`, fonts, and configured ASR backends.
- `vf init <videos_dir>` — inventory all clips (resolution, FPS, HDR, audio tracks) into `edit/inventory.json` and scaffold `edit/project.md`.
- `vf probe <video...>` — inspect resolution, rotation, portrait/landscape, FPS, HDR, duration, audio tracks.
- `vf transcribe <file_or_dir> [--provider auto|faster-whisper|openai|elevenlabs|srt] [--language zh|en] [--audio-track N]` — transcribe with caching and silence guard (`< -60 dBFS`).
- `vf pack <edit_dir>` — generate `takes_packed.md` (CJK & English spacing-aware).
- `vf scan <edit_dir>` — pre-scan transcripts for EN/CJK filler words and long silences (`edit/prescan.json`).
- `vf timeline <video> <start> <end>` — filmstrip + RMS waveform + word labels PNG.
- `vf timeline --edl <edit/edl.json>` — full-project visual timeline overview PNG.
- `vf grade <video> --analyze` / `vf grade <in> -o <out> [--preset subtle|neutral_punch|warm_cinematic|none]` — data-driven `±8%` bounded auto-grade or preset.
- `vf render <edit/edl.json> -o <out.mp4> [--draft|--preview] [--resolution 1920x1080] [--build-subtitles] [--subtitle-style auto|bold-overlay|cjk-clean|natural-sentence] [--no-loudnorm] [--fps 30]`
  - `--draft`: 720p `ultrafast` CRF 28 (fast cut-point verification, 1-pass loudnorm)
  - `--preview`: 1080p `medium` CRF 22 (QC-ready preview, 2-pass loudnorm)
  - default (final): 1080p `fast` CRF 20 (2-pass `-14 LUFS` / `-1 dBTP` loudnorm)
  - Mixed aspect ratios/resolutions are automatically letterboxed/pillarboxed to a uniform canvas (`setsar=1`) so lossless concat never fails.
- `vf eval <rendered.mp4> --edl <edit/edl.json>` — automated Self-Eval: renders EDL overview + start/end + every cut-boundary `±1.5s` PNG, runs `ebur128` loudness check, checks duration drift, and writes `eval_report.json` + dark-mode `eval_report.html`.

## Workflow

1. **Preflight**: Run `vf doctor` if first time in this environment. Check `<videos_dir>/edit/project.md` if resuming.
2. **Inventory**: Run `vf probe` on sources, `vf transcribe <videos_dir>`, and `vf pack <videos_dir>/edit`.
3. **Strategy**: Summarize what you found in plain language and ask tailored questions (goal, target aspect/length, language/subtitle preference, pacing, grade, animation slots). Propose a concise plan and **wait for confirmation**.
4. **Execute**:
   - Write `<videos_dir>/edit/edl.json`.
   - Inspect ambiguous cuts with `vf timeline <video> <start> <end>` and overview with `vf timeline --edl <edit/edl.json>`.
   - If animations are needed, spawn parallel sub-agents into `edit/animations/slot_<id>/` (HyperFrames, Remotion, Manim, or PIL).
   - Render preview: `vf render edit/edl.json -o edit/preview.mp4 --preview --build-subtitles`.
5. **Self-Eval (Mandatory before showing user)**:
   - Run `vf eval edit/preview.mp4 --edl edit/edl.json`.
   - Inspect generated cut-boundary PNGs in `edit/verify/eval/` for visual jumps, waveform pops, hidden captions, or misaligned overlays.
   - Check `eval_report.json` (`duration`, `integrated_lufs`, `true_peak_dbtp`). Remember: you cannot hear audio, so report measured numbers honestly.
   - Fix -> re-render -> re-eval (max 3 passes).
6. **Iterate & Persist**: Apply user feedback, render final (`vf render edit/edl.json -o edit/final.mp4 --build-subtitles`), and append a session log to `edit/project.md`.

## EDL v1 Format

```json
{
  "version": 1,
  "audio_track": 0,
  "sources": {
    "clip01": "../clip01.mp4",
    "clip02": "../clip02.mp4"
  },
  "ranges": [
    {
      "source": "clip01",
      "start": 2.40,
      "end": 8.60,
      "beat": "HOOK",
      "quote": "开场核心观点",
      "reason": "节奏最干净，避开前面口误"
    }
  ],
  "grade": "auto",
  "subtitle_style": "auto",
  "overlays": [
    {
      "file": "animations/slot_1/render.mp4",
      "start_in_output": 0.0,
      "duration": 4.0,
      "x": 0,
      "y": 0
    }
  ],
  "subtitles": "master.srt"
}
```

## Subtitle Defaults (Auto-Adaptive)

- **CJK detected**: uses `cjk-clean` (10–16 char natural chunks, preserves mixed English case, auto-selects `Microsoft YaHei` / `PingFang SC` / `Noto Sans CJK SC`).
- **Latin detected**: uses `bold-overlay` (2–3 word UPPERCASE chunks, `Arial` / `Helvetica` / `DejaVu Sans`).
- **Orientation safe-zone**: Portrait (`9:16`) defaults `MarginV=85` (clears Shorts/Reels/TikTok/Douyin bottom UI); Landscape (`16:9`) defaults `MarginV=28`.
