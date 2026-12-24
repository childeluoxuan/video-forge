"""Agent workflow helpers: footage inventory (`vf init`) and filler/silence pre-scan (`vf scan`)."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from video_forge.platform_utils import probe_video
from video_forge.schema import find_videos, transcript_keys

EN_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "ah", "ahh", "hmm"}
CJK_FILLERS = {"嗯", "啊", "呃", "额", "那个", "就是说", "然后呢"}


def init_project(videos_dir: Path, edit_dir: Path | None = None) -> dict[str, Any]:
    """Inventory all videos in `videos_dir`, create `edit/`, and scaffold `project.md`."""
    videos_dir = videos_dir.resolve()
    if not videos_dir.is_dir():
        raise NotADirectoryError(f"Not a directory: {videos_dir}")

    edit = (edit_dir or (videos_dir / "edit")).resolve()
    edit.mkdir(parents=True, exist_ok=True)

    videos = find_videos(videos_dir)
    keys = transcript_keys(edit, videos)
    items: list[dict[str, Any]] = []
    resolutions: set[str] = set()
    fps_set: set[str] = set()
    hdr_clips: list[str] = []
    multi_track_clips: list[str] = []
    total_dur = 0.0

    for v in videos:
        info = probe_video(v)
        d = info.to_dict()
        d["stem"] = v.stem
        d["transcript_key"] = keys[v]
        items.append(d)
        total_dur += info.duration
        resolutions.add(f"{info.displayed_width}x{info.displayed_height}")
        if info.fps:
            fps_set.add(info.fps)
        if info.is_hdr:
            hdr_clips.append(v.name)
        if info.audio_tracks > 1:
            multi_track_clips.append(f"{v.name} ({info.audio_tracks} tracks)")

    notes: list[str] = []
    if len(resolutions) > 1:
        notes.append(f"Mixed resolutions detected ({', '.join(sorted(resolutions))}) — render will auto-pad to uniform canvas.")
    if len(fps_set) > 1:
        notes.append(f"Mixed frame rates detected ({', '.join(sorted(fps_set))}) — render will lock to first clip FPS or --fps.")
    if hdr_clips:
        notes.append(f"HDR footage detected ({', '.join(hdr_clips)}) — auto HDR->SDR tonemap will run.")
    if multi_track_clips:
        notes.append(f"Multi-track audio detected ({', '.join(multi_track_clips)}) — check --audio-track before transcribing.")

    inventory: dict[str, Any] = {
        "videos_dir": str(videos_dir),
        "edit_dir": str(edit),
        "clip_count": len(items),
        "total_duration_s": round(total_dur, 2),
        "notes": notes,
        "clips": items,
    }
    (edit / "inventory.json").write_text(json.dumps(inventory, indent=2, ensure_ascii=False), encoding="utf-8")

    project_md = edit / "project.md"
    if not project_md.exists():
        project_md.write_text(
            f"# Video Forge Session Memory\n\n"
            f"## Session 1 — {date.today().isoformat()}\n\n"
            f"- **Source dir:** `{videos_dir}` ({len(items)} clip(s), {total_dur:.1f}s total)\n"
            f"- **Strategy:** _pending user confirmation_\n"
            f"- **Decisions:** _none yet_\n"
            f"- **Outstanding:** _transcribe -> pack -> confirm plan -> render -> eval_\n",
            encoding="utf-8",
        )

    return inventory


def scan_transcripts(edit_dir: Path, *, silence_min_s: float = 1.0) -> dict[str, Any]:
    """Pre-scan cached transcripts for filler words (EN + CJK) and long silence gaps."""
    transcripts_dir = edit_dir.resolve() / "transcripts"
    if not transcripts_dir.is_dir():
        raise FileNotFoundError(f"No transcripts directory at {transcripts_dir}")

    json_files = sorted(transcripts_dir.glob("*.json"))
    if not json_files:
        raise FileNotFoundError(f"No transcript JSON files in {transcripts_dir}")

    per_file: list[dict[str, Any]] = []
    total_fillers = 0
    total_long_silences = 0

    for jf in json_files:
        data = json.loads(jf.read_text(encoding="utf-8"))
        words = data.get("words", [])
        fillers: list[dict[str, Any]] = []
        silences: list[dict[str, Any]] = []

        prev_end: float | None = None
        for w in words:
            if w.get("type", "word") != "word":
                continue
            ws, we = w.get("start"), w.get("end")
            if ws is None or we is None:
                continue
            ws_f, we_f = float(ws), float(we)

            if prev_end is not None and (ws_f - prev_end) >= silence_min_s:
                silences.append(
                    {
                        "start": round(prev_end, 2),
                        "end": round(ws_f, 2),
                        "duration_s": round(ws_f - prev_end, 2),
                    }
                )
            prev_end = max(prev_end or 0.0, we_f)

            raw = (w.get("text") or "").strip()
            cleaned = re.sub(r"^[.,!?;:，。！？；：]+|[.,!?;:，。！？；：]+$", "", raw).lower()
            if cleaned in EN_FILLERS or cleaned in CJK_FILLERS:
                fillers.append({"text": raw, "start": round(ws_f, 2), "end": round(we_f, 2)})

        total_fillers += len(fillers)
        total_long_silences += len(silences)
        per_file.append(
            {
                "source": jf.stem,
                "filler_count": len(fillers),
                "long_silence_count": len(silences),
                "fillers": fillers[:30],
                "long_silences": silences[:30],
            }
        )

    report: dict[str, Any] = {
        "edit_dir": str(edit_dir.resolve()),
        "silence_threshold_s": silence_min_s,
        "total_fillers": total_fillers,
        "total_long_silences": total_long_silences,
        "files": per_file,
    }
    (edit_dir / "prescan.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
