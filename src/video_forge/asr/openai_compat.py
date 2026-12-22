"""OpenAI-compatible Whisper API backend (OpenAI, Groq, SiliconFlow, local Whisper servers)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import requests

from video_forge.asr.base import ASRProvider
from video_forge.platform_utils import contains_cjk, load_env_value
from video_forge.schema import make_transcript_payload


def _distribute_segment_to_words(text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Fallback when an OpenAI-compatible server only returns segment-level timestamps."""
    text = text.strip()
    if not text:
        return []
    if contains_cjk(text):
        tokens = [
            t
            for t in re.findall(
                r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]|[A-Za-z0-9_'-]+|[.,!?;:，。！？；：、]",
                text,
            )
            if t.strip()
        ]
    else:
        tokens = text.split()
    if not tokens:
        return []
    dur = max(0.05, end - start)
    weights = [max(1, len(tok)) for tok in tokens]
    total_w = sum(weights)
    cursor = start
    out: list[dict[str, Any]] = []
    for tok, w in zip(tokens, weights, strict=True):
        piece = dur * (w / total_w)
        out.append({"text": tok, "start": cursor, "end": cursor + piece, "type": "word"})
        cursor += piece
    return out


class OpenAICompatProvider(ASRProvider):
    name = "openai"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        self.api_key = api_key or load_env_value("OPENAI_API_KEY")
        if not self.api_key:
            raise RuntimeError(
                "OPENAI_API_KEY not found in environment or .env. "
                "Configure OPENAI_API_KEY (and optionally OPENAI_BASE_URL / OPENAI_ASR_MODEL) "
                "or use --provider faster-whisper|elevenlabs|srt."
            )
        self.base_url = (base_url or load_env_value("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model = model or load_env_value("OPENAI_ASR_MODEL") or "whisper-1"

    def transcribe_audio(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
        num_speakers: int | None = None,
        audio_track: int = 0,
        source_video: Path | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/audio/transcriptions"
        data: list[tuple[str, str]] = [
            ("model", self.model),
            ("response_format", "verbose_json"),
            ("timestamp_granularities[]", "word"),
            ("timestamp_granularities[]", "segment"),
        ]
        if language:
            data.append(("language", language))

        with open(audio_path, "rb") as f:
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                files={"file": (audio_path.name, f, "audio/wav")},
                data=data,
                timeout=1800,
            )

        if resp.status_code != 200:
            raise RuntimeError(f"OpenAI-compatible ASR ({url}) returned {resp.status_code}: {resp.text[:500]}")

        raw = resp.json()
        words: list[dict[str, Any]] = []
        if isinstance(raw.get("words"), list) and raw["words"]:
            for w in raw["words"]:
                tok = (w.get("word") or w.get("text") or "").strip()
                if not tok:
                    continue
                words.append(
                    {
                        "text": tok,
                        "start": float(w["start"]),
                        "end": float(w["end"]),
                        "type": "word",
                    }
                )
        elif isinstance(raw.get("segments"), list):
            for seg in raw["segments"]:
                if isinstance(seg.get("words"), list) and seg["words"]:
                    for w in seg["words"]:
                        tok = (w.get("word") or w.get("text") or "").strip()
                        if tok:
                            words.append(
                                {
                                    "text": tok,
                                    "start": float(w["start"]),
                                    "end": float(w["end"]),
                                    "type": "word",
                                }
                            )
                else:
                    words.extend(
                        _distribute_segment_to_words(
                            seg.get("text", ""),
                            float(seg.get("start", 0.0)),
                            float(seg.get("end", 0.0)),
                        )
                    )

        return make_transcript_payload(
            provider=self.name,
            words=words,
            language=raw.get("language") or language,
            text=raw.get("text"),
            audio_track=audio_track,
            metadata={"base_url": self.base_url, "model": self.model},
        )
