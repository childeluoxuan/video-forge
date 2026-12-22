"""Pack word-level transcripts into a compact, CJK/Latin-aware phrase markdown (`takes_packed.md`)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from video_forge.platform_utils import contains_cjk


def format_time(seconds: float) -> str:
    """Format seconds as fixed-width NNN.NN for clean visual alignment."""
    return f"{seconds:06.2f}"


def format_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    m = int(seconds // 60)
    s = seconds - m * 60
    return f"{m}m {s:04.1f}s"


def join_tokens(tokens: list[str]) -> str:
    """Join word tokens cleanly for both CJK and Latin (and mixed CJK+English) text."""
    if not tokens:
        return ""
    out: list[str] = []
    for tok in tokens:
        tok = tok.strip()
        if not tok:
            continue
        if not out:
            out.append(tok)
            continue
        prev = out[-1]
        # No space before punctuation
        if tok[0] in ".,!?;:，。！？；：、）)]}":
            out.append(tok)
        # No space between two CJK characters
        elif contains_cjk(prev[-1]) and contains_cjk(tok[0]):
            out.append(tok)
        # No space after CJK punctuation or opening brackets
        elif prev[-1] in "，。！？；：、（）([{":
            out.append(tok)
        else:
            out.append(" " + tok)
    text = "".join(out)
    text = re.sub(r"\s+([.,!?;:，。！？；：])", r"\1", text)
    return text


def group_into_phrases(
    words: list[dict[str, Any]],
    silence_threshold: float = 0.5,
) -> list[dict[str, Any]]:
    """Group word-level tokens into phrases breaking on silences >= threshold or speaker change."""
    phrases: list[dict[str, Any]] = []
    current_words: list[dict[str, Any]] = []
    current_start: float | None = None
    current_speaker: str | None = None

    def flush() -> None:
        nonlocal current_words, current_start, current_speaker
        if not current_words:
            return
        parts: list[str] = []
        for w in current_words:
            t = w.get("type", "word")
            raw = (w.get("text") or "").strip()
            if not raw:
                continue
            if t == "audio_event" and not raw.startswith("("):
                raw = f"({raw})"
            parts.append(raw)
        if parts:
            end_time = current_words[-1].get("end", current_words[-1].get("start", current_start or 0.0))
            phrases.append(
                {
                    "start": float(current_start or 0.0),
                    "end": float(end_time),
                    "text": join_tokens(parts),
                    "speaker_id": current_speaker,
                }
            )
        current_words = []
        current_start = None
        current_speaker = None

    prev_end: float | None = None
    for w in words:
        t = w.get("type", "word")
        if t == "spacing":
            s, e = w.get("start"), w.get("end")
            if s is not None and e is not None and (float(e) - float(s)) >= silence_threshold:
                flush()
            continue

        start = w.get("start")
        if start is None:
            continue
        start_f = float(start)
        speaker = w.get("speaker_id")

        if current_speaker is not None and speaker is not None and speaker != current_speaker:
            flush()
        if prev_end is not None and (start_f - prev_end) >= silence_threshold:
            flush()

        if current_start is None:
            current_start = start_f
            current_speaker = speaker
        current_words.append(w)
        prev_end = float(w.get("end", start_f))

    flush()
    return phrases


def pack_transcripts(
    edit_dir: Path,
    *,
    silence_threshold: float = 0.5,
    output_path: Path | None = None,
) -> Path:
    """Pack all JSON transcripts in `<edit_dir>/transcripts/` into `takes_packed.md`."""
    transcripts_dir = edit_dir / "transcripts"
    if not transcripts_dir.is_dir():
        raise FileNotFoundError(f"No transcripts directory at {transcripts_dir}")

    json_files = sorted(transcripts_dir.glob("*.json"))
    if not json_files:
        raise FileNotFoundError(f"No transcript .json files in {transcripts_dir}")

    lines: list[str] = [
        "# Packed transcripts",
        "",
        f"Phrase-level, grouped on silences >= {silence_threshold:.1f}s or speaker change.",
        "Use `[start-end]` ranges to address cuts in `edl.json`.",
        "",
    ]

    total_phrases = 0
    total_duration = 0.0
    for jf in json_files:
        data = json.loads(jf.read_text(encoding="utf-8"))
        phrases = group_into_phrases(data.get("words", []), silence_threshold=silence_threshold)
        dur = (phrases[-1]["end"] - phrases[0]["start"]) if phrases else 0.0
        total_phrases += len(phrases)
        total_duration += dur

        lang = data.get("language") or ""
        provider = data.get("provider") or ""
        meta = f", {lang}" if lang else ""
        if provider:
            meta += f", {provider}"

        lines.append(f"## {jf.stem}  (duration: {format_duration(dur)}, {len(phrases)} phrases{meta})")
        if not phrases:
            lines.append("  _no speech detected_")
            lines.append("")
            continue
        for p in phrases:
            spk = p.get("speaker_id")
            if spk is not None:
                spk_s = str(spk)
                if spk_s.startswith("speaker_"):
                    spk_s = spk_s[len("speaker_") :]
                spk_tag = f" S{spk_s}"
            else:
                spk_tag = ""
            lines.append(f"  [{format_time(p['start'])}-{format_time(p['end'])}]{spk_tag} {p['text']}")
        lines.append("")

    out = output_path or (edit_dir / "takes_packed.md")
    out.write_text("\n".join(lines), encoding="utf-8")
    kb = out.stat().st_size / 1024
    print(f"packed {len(json_files)} transcript(s) -> {out}")
    print(f"  {total_phrases} phrases, {format_duration(total_duration)} total runtime, {kb:.1f} KB")
    return out
