"""Multilingual (CJK + Latin) subtitle chunking, orientation-aware styling, and SRT generation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from video_forge.pack import join_tokens
from video_forge.platform_utils import contains_cjk, default_subtitle_font_name
from video_forge.schema import resolve_transcript_path, source_reference, transcript_keys

PUNCT_BREAK = set(".,!?;:，。！？；：、")
TRAILING_STRIP = ",;:，；：、"

# Latin chunking defaults (fast social bold-overlay)
LATIN_CHUNK_WORDS = 2
LATIN_CHUNK_MAX_WORDS = 3
CHUNK_MIN_S = 0.35
CHUNK_PAUSE_S = 0.30

# CJK chunking defaults (character-width budget)
CJK_CHUNK_CHARS = 12
CJK_CHUNK_MAX_CHARS = 16


def _srt_timestamp(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _words_in_range(transcript: dict[str, Any], t_start: float, t_end: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for w in transcript.get("words", []):
        if w.get("type", "word") != "word":
            continue
        ws, we = w.get("start"), w.get("end")
        if ws is None or we is None:
            continue
        ws_f, we_f = float(ws), float(we)
        if we_f <= t_start or ws_f >= t_end:
            continue
        out.append(w)
    return out


def _display_units(text: str) -> int:
    """Count visual character width units (CJK=1, Latin word roughly 0.6 per char)."""
    units = 0.0
    for ch in text:
        if contains_cjk(ch):
            units += 1.0
        elif not ch.isspace():
            units += 0.55
    return max(1, int(round(units)))


def chunk_words(
    words: list[dict[str, Any]],
    *,
    style: str = "auto",
) -> list[list[dict[str, Any]]]:
    """Group transcript words into readable caption cues for both CJK and Latin scripts.

    Styles:
      - `auto`: detects CJK vs Latin automatically
      - `bold-overlay`: 2-3 word chunks (Latin) or 8-12 char chunks (CJK)
      - `cjk-clean`: 10-16 CJK char natural chunks
      - `natural-sentence`: 5-8 Latin words or 14-18 CJK chars
    """
    filtered = [w for w in words if (w.get("text") or "").strip()]
    if not filtered:
        return []

    sample_text = "".join((w.get("text") or "") for w in filtered[:40])
    is_cjk = contains_cjk(sample_text)

    if style == "auto":
        effective_style = "cjk-clean" if is_cjk else "bold-overlay"
    else:
        effective_style = style

    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_units = 0

    if is_cjk or effective_style == "cjk-clean":
        target_chars = 10 if effective_style == "bold-overlay" else (16 if effective_style == "natural-sentence" else CJK_CHUNK_CHARS)
        max_chars = 14 if effective_style == "bold-overlay" else (20 if effective_style == "natural-sentence" else CJK_CHUNK_MAX_CHARS)

        for i, w in enumerate(filtered):
            tok = w["text"].strip()
            current.append(w)
            current_units += _display_units(tok)
            nxt = filtered[i + 1] if i + 1 < len(filtered) else None
            gap = (float(nxt["start"]) - float(w["end"])) if nxt else 0.0
            dur = float(w["end"]) - float(current[0]["start"])

            if (
                nxt is None
                or tok[-1] in PUNCT_BREAK
                or gap >= CHUNK_PAUSE_S
                or current_units >= max_chars
                or (current_units >= target_chars and dur >= CHUNK_MIN_S)
            ):
                chunks.append(current)
                current = []
                current_units = 0
        return chunks

    # Latin chunking
    target_words = 6 if effective_style == "natural-sentence" else LATIN_CHUNK_WORDS
    max_words = 9 if effective_style == "natural-sentence" else LATIN_CHUNK_MAX_WORDS

    for i, w in enumerate(filtered):
        tok = w["text"].strip()
        current.append(w)
        nxt = filtered[i + 1] if i + 1 < len(filtered) else None
        gap = (float(nxt["start"]) - float(w["end"])) if nxt else 0.0
        dur = float(w["end"]) - float(current[0]["start"])

        if (
            nxt is None
            or tok[-1] in PUNCT_BREAK
            or gap >= CHUNK_PAUSE_S
            or len(current) >= max_words
            or (len(current) >= target_words and dur >= CHUNK_MIN_S)
        ):
            chunks.append(current)
            current = []
    return chunks


def build_subtitle_force_style(
    *,
    is_portrait: bool = False,
    prefer_cjk: bool = False,
    style: str = "auto",
    font_name: str | None = None,
    font_size: int | None = None,
    margin_v: int | None = None,
) -> str:
    """Build a platform- & orientation-aware libass `force_style` string.

    - Portrait (9:16): defaults `MarginV=85` to clear TikTok/Reels/Shorts/Douyin bottom UI.
    - Landscape (16:9): defaults `MarginV=28` so captions sit cleanly near the lower third.
    """
    resolved_font = font_name or default_subtitle_font_name(prefer_cjk=prefer_cjk)
    if font_size is None:
        if style == "natural-sentence":
            font_size = 16 if not is_portrait else 15
        else:
            font_size = 18 if not is_portrait else 17

    if margin_v is None:
        margin_v = 85 if is_portrait else 28

    return (
        f"FontName={resolved_font},FontSize={font_size},Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H00000000,"
        f"BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV={margin_v}"
    )


def build_master_srt(
    edl: dict[str, Any],
    edit_dir: Path,
    out_path: Path,
    *,
    style: str = "auto",
    uppercase: bool | None = None,
) -> tuple[Path, bool]:
    """Build an output-timeline master SRT from EDL ranges and per-source transcripts.

    Returns `(out_path, has_cjk)` so downstream rendering picks the right font family.
    """
    entries: list[tuple[float, float, str]] = []
    seg_offset = 0.0
    # Keep the EDL default in sync with extract_all_segments.
    default_track = int(edl.get("audio_track", 0))
    sources = {name: (edit_dir / path).resolve() for name, path in edl.get("sources", {}).items()}
    keys = transcript_keys(edit_dir, list(sources.values()))
    detected_cjk = False

    for r in edl["ranges"]:
        src_name = r["source"]
        seg_start = float(r["start"])
        seg_end = float(r["end"])
        seg_duration = seg_end - seg_start
        seg_track = int(r.get("audio_track", default_track))

        video = sources.get(src_name)
        key = keys[video] if video else src_name
        tr_path = resolve_transcript_path(edit_dir, key, audio_track=seg_track)
        if tr_path is None and video and key == video.stem and key != src_name:
            # Older projects may store transcripts under an EDL alias.
            tr_path = resolve_transcript_path(edit_dir, src_name, audio_track=seg_track)
        if tr_path is None:
            print(f"  warning: no transcript found for '{src_name}' (track={seg_track}), skipping captions")
            seg_offset += seg_duration
            continue

        transcript = json.loads(tr_path.read_text(encoding="utf-8"))
        owner = transcript.get("source_video")
        if video and owner and owner != source_reference(edit_dir, video):
            print(f"  warning: {tr_path.name} belongs to {owner}, skipping captions for '{src_name}'")
            seg_offset += seg_duration
            continue
        if transcript.get("audio_track", seg_track) != seg_track:
            print(f"  warning: {tr_path.name} does not match track {seg_track}, skipping captions")
            seg_offset += seg_duration
            continue
        words_in_seg = _words_in_range(transcript, seg_start, seg_end)
        if not words_in_seg:
            seg_offset += seg_duration
            continue

        seg_text_probe = "".join((w.get("text") or "") for w in words_in_seg[:30])
        seg_is_cjk = contains_cjk(seg_text_probe)
        if seg_is_cjk:
            detected_cjk = True

        use_upper = (
            uppercase
            if uppercase is not None
            else (not seg_is_cjk and style in ("auto", "bold-overlay"))
        )

        for chunk in chunk_words(words_in_seg, style=style):
            local_start = max(seg_start, float(chunk[0].get("start", seg_start)))
            local_end = min(seg_end, float(chunk[-1].get("end", seg_end)))
            out_start = max(0.0, local_start - seg_start) + seg_offset
            out_end = max(0.0, local_end - seg_start) + seg_offset
            if out_end <= out_start:
                out_end = out_start + 0.4

            text = join_tokens([(w.get("text") or "").strip() for w in chunk])
            text = re.sub(r"\s+", " ", text).strip().rstrip(TRAILING_STRIP)
            if use_upper:
                text = text.upper()
            if text:
                entries.append((out_start, out_end, text))

        seg_offset += seg_duration

    entries.sort(key=lambda e: e[0])
    lines: list[str] = []
    for idx, (a, b, t) in enumerate(entries, start=1):
        lines.append(str(idx))
        lines.append(f"{_srt_timestamp(a)} --> {_srt_timestamp(b)}")
        lines.append(t)
        lines.append("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"master SRT -> {out_path.name} ({len(entries)} cues, cjk={'yes' if detected_cjk else 'no'})")
    return out_path, detected_cjk
