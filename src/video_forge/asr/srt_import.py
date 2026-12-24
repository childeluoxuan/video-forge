"""Import existing .srt or .vtt subtitle files into video-forge's word-level transcript schema."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from video_forge.asr.base import ASRProvider
from video_forge.asr.openai_compat import _distribute_segment_to_words
from video_forge.platform_utils import contains_cjk
from video_forge.schema import make_transcript_payload

_TIME_RE = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})"
)


def _parse_ts(match: re.Match[str]) -> float:
    h = int(match.group("h"))
    m = int(match.group("m"))
    s = int(match.group("s"))
    ms_str = match.group("ms").ljust(3, "0")
    ms = int(ms_str)
    return h * 3600 + m * 60 + s + ms / 1000.0


def parse_srt_text(content: str) -> list[dict[str, Any]]:
    """Parse SRT or WebVTT text into standardized word-level entries."""
    # Strip BOM and WEBVTT header
    cleaned = content.lstrip("\ufeff").replace("\r\n", "\n")
    blocks = re.split(r"\n\s*\n", cleaned)
    words: list[dict[str, Any]] = []

    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        ts_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if ts_idx is None:
            continue
        parts = lines[ts_idx].split("-->")
        if len(parts) != 2:
            continue
        m_start = _TIME_RE.search(parts[0])
        m_end = _TIME_RE.search(parts[1])
        if not m_start or not m_end:
            continue
        start = _parse_ts(m_start)
        end = _parse_ts(m_end)
        cue_text = " ".join(lines[ts_idx + 1 :]).strip()
        # Remove basic HTML/ASS tags like <i> or {\an8}
        cue_text = re.sub(r"<[^>]+>|\{[^}]+\}", "", cue_text).strip()
        if not cue_text:
            continue
        words.extend(_distribute_segment_to_words(cue_text, start, end))

    return words


class SrtImportProvider(ASRProvider):
    """Imports a sidecar `<video>.srt` / `<video>.vtt` or explicit `--srt` file."""

    name = "srt"

    def __init__(self, srt_path: Path | None = None) -> None:
        self.srt_path = srt_path

    def transcribe_audio(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
        num_speakers: int | None = None,
        audio_track: int = 0,
        source_video: Path | None = None,
    ) -> dict[str, Any]:
        target = self.srt_path
        if target is None and source_video is not None:
            # Prefer clip.mov.srt / clip.mp4.srt before a shared clip.srt.
            candidates = (
                source_video.with_name(name + ext)
                for name in (source_video.name, source_video.stem)
                for ext in (".srt", ".vtt")
            )
            target = next((path for path in candidates if path.is_file()), None)
        if target is None or not target.is_file():
            raise RuntimeError(
                "No SRT/VTT file found for srt provider. Pass --srt <path> or place "
                "<video_stem>.srt next to the video."
            )

        raw_text = target.read_text(encoding="utf-8-sig")
        words = parse_srt_text(raw_text)
        joined = "".join(w["text"] for w in words) if contains_cjk(raw_text) else " ".join(w["text"] for w in words)
        inferred_lang = language or ("zh" if contains_cjk(raw_text) else "en")
        return make_transcript_payload(
            provider=self.name,
            words=words,
            language=inferred_lang,
            text=joined,
            audio_track=audio_track,
            metadata={"source_srt": str(target.resolve())},
        )
