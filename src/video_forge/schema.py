"""Unified transcript & EDL schema helpers, including multi-track transcript resolution."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

TRANSCRIPT_SCHEMA_VERSION = 1
EDL_SCHEMA_VERSION = 1
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm"}


def find_videos(videos_dir: Path) -> list[Path]:
    """Return sorted video files directly inside the source directory."""
    return sorted(p for p in videos_dir.iterdir() if p.suffix.lower() in VIDEO_EXTS and p.is_file())


def source_reference(edit_dir: Path, video: Path) -> str:
    """Identify new caches relative to the project so moving it preserves ownership."""
    try:
        return Path(os.path.relpath(video.resolve(), edit_dir.resolve())).as_posix()
    except ValueError:  # Separate Windows drives have no relative path.
        return video.resolve().as_posix()


def transcript_keys(edit_dir: Path, videos: list[Path]) -> dict[Path, str]:
    """Use the full filename for ambiguous stems, including single-file invocations."""
    # Include siblings even if an EDL uses only one of two same-stem videos.
    siblings = set(videos)
    for parent in {v.parent for v in videos}:
        if parent.is_dir():
            siblings.update(find_videos(parent))
    counts = Counter((v.parent, v.stem.casefold()) for v in siblings)

    # Keep using a qualified cache after a sibling is removed. Reserve names
    # like clip.mp4 and clip.track1 for the cache naming scheme itself.
    cached = {
        re.sub(r"\.track[0-9]+$", "", path.stem).casefold()
        for path in (edit_dir / "transcripts").glob("*.json")
    }
    keys = {}
    for video in videos:
        stem = video.stem.casefold()
        qualify = (
            counts[video.parent, stem] > 1
            or video.name.casefold() in cached
            or Path(stem).suffix in VIDEO_EXTS
            or re.search(r"\.track[0-9]+$", stem)
        )
        keys[video] = video.name if qualify else video.stem
    return keys


def transcript_path(edit_dir: Path, video_stem: str, audio_track: int = 0) -> Path:
    """Canonical path for a cached transcript JSON.

    Track 0 uses `<stem>.json` for backward compatibility; non-zero tracks use
    `<stem>.track<N>.json`.
    """
    suffix = "" if audio_track == 0 else f".track{audio_track}"
    return edit_dir / "transcripts" / f"{video_stem}{suffix}.json"


def resolve_transcript_path(
    edit_dir: Path,
    source_name: str,
    audio_track: int | None = None,
) -> Path | None:
    """Match an explicit track exactly. Only unqualified lookups may auto-select a track."""
    transcripts_dir = edit_dir / "transcripts"
    if not transcripts_dir.is_dir():
        return None

    if audio_track is not None:
        exact = transcript_path(edit_dir, source_name, audio_track)
        return exact if exact.is_file() else None

    default_path = transcripts_dir / f"{source_name}.json"
    if default_path.is_file():
        return default_path

    pattern = re.compile(rf"{re.escape(source_name)}\.track([0-9]+)\.json")
    matches = (
        (int(match[1]), path)
        for path in transcripts_dir.iterdir()
        if (match := pattern.fullmatch(path.name)) and path.is_file()
    )
    return min(matches, default=(0, None))[1]


def make_transcript_payload(
    *,
    provider: str,
    words: list[dict[str, Any]],
    language: str | None = None,
    text: str | None = None,
    audio_track: int = 0,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a standardized word-level transcript dictionary compatible with video-use."""
    normalized_words: list[dict[str, Any]] = []
    for w in words:
        entry: dict[str, Any] = {
            "text": str(w.get("text", "")),
            "start": round(float(w["start"]), 3) if w.get("start") is not None else None,
            "end": round(float(w["end"]), 3) if w.get("end") is not None else None,
            "type": str(w.get("type", "word")),
        }
        if w.get("speaker_id") is not None:
            entry["speaker_id"] = str(w["speaker_id"])
        normalized_words.append(entry)

    if text is None:
        text = " ".join(
            w["text"].strip()
            for w in normalized_words
            if w.get("type") == "word" and w["text"].strip()
        )

    payload: dict[str, Any] = {
        "schema_version": TRANSCRIPT_SCHEMA_VERSION,
        "provider": provider,
        "language": language,
        "audio_track": audio_track,
        "text": text,
        "words": normalized_words,
    }
    if metadata:
        payload["metadata"] = metadata
    return payload


def load_edl(edl_path: Path) -> dict[str, Any]:
    """Load and validate an EDL JSON file."""
    data = json.loads(edl_path.read_text(encoding="utf-8"))
    errors = validate_edl(data)
    if errors:
        raise ValueError("Invalid EDL:\n  - " + "\n  - ".join(errors))
    return data


def validate_edl(edl: dict[str, Any]) -> list[str]:
    """Validate an EDL dictionary and return a list of human-readable errors."""
    errors: list[str] = []
    if not isinstance(edl, dict):
        return ["EDL root must be a JSON object"]

    sources = edl.get("sources")
    if not isinstance(sources, dict) or not sources:
        errors.append("EDL must contain a non-empty 'sources' mapping")

    ranges = edl.get("ranges")
    if not isinstance(ranges, list) or not ranges:
        errors.append("EDL must contain a non-empty 'ranges' list")
    else:
        for i, r in enumerate(ranges):
            if not isinstance(r, dict):
                errors.append(f"ranges[{i}] must be an object")
                continue
            src = r.get("source")
            if isinstance(sources, dict) and src not in sources:
                errors.append(f"ranges[{i}].source '{src}' not found in EDL sources")
            try:
                start = float(r["start"])
                end = float(r["end"])
                if start < 0:
                    errors.append(f"ranges[{i}].start must be >= 0")
                if end <= start:
                    errors.append(f"ranges[{i}].end ({end}) must be > start ({start})")
            except (KeyError, TypeError, ValueError):
                errors.append(f"ranges[{i}] must have numeric 'start' and 'end'")

    overlays = edl.get("overlays")
    if overlays is not None:
        if not isinstance(overlays, list):
            errors.append("'overlays' must be a list")
        else:
            for i, ov in enumerate(overlays):
                if not isinstance(ov, dict):
                    errors.append(f"overlays[{i}] must be an object")
                    continue
                if not ov.get("file"):
                    errors.append(f"overlays[{i}] missing 'file'")
                try:
                    t = float(ov["start_in_output"])
                    dur = float(ov["duration"])
                    if t < 0 or dur <= 0:
                        errors.append(f"overlays[{i}] requires start_in_output >= 0 and duration > 0")
                except (KeyError, TypeError, ValueError):
                    errors.append(f"overlays[{i}] requires numeric 'start_in_output' and 'duration'")

    music = edl.get("music")
    if music is not None:
        if not isinstance(music, dict) or not music.get("file"):
            errors.append("'music' must be an object containing a non-empty 'file' path")

    return errors
