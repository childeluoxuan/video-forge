"""ElevenLabs Scribe ASR backend (word-level timestamps, diarization, audio events)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from video_forge.asr.base import ASRProvider
from video_forge.platform_utils import load_env_value
from video_forge.schema import make_transcript_payload

SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"


class ElevenLabsProvider(ASRProvider):
    name = "elevenlabs"

    def __init__(self, api_key: str | None = None, model_id: str = "scribe_v1") -> None:
        self.api_key = api_key or load_env_value("ELEVENLABS_API_KEY")
        if not self.api_key:
            raise RuntimeError(
                "ELEVENLABS_API_KEY not found in environment or .env. "
                "Set it or choose another ASR provider (--provider faster-whisper|openai|srt)."
            )
        self.model_id = model_id

    def transcribe_audio(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
        num_speakers: int | None = None,
        audio_track: int = 0,
        source_video: Path | None = None,
    ) -> dict[str, Any]:
        data: dict[str, str] = {
            "model_id": self.model_id,
            "diarize": "true",
            "tag_audio_events": "true",
            "timestamps_granularity": "word",
        }
        if language:
            data["language_code"] = language
        if num_speakers:
            data["num_speakers"] = str(num_speakers)

        with open(audio_path, "rb") as f:
            resp = requests.post(
                SCRIBE_URL,
                headers={"xi-api-key": self.api_key},
                files={"file": (audio_path.name, f, "audio/wav")},
                data=data,
                timeout=1800,
            )

        if resp.status_code != 200:
            raise RuntimeError(f"ElevenLabs Scribe returned {resp.status_code}: {resp.text[:500]}")

        raw = resp.json()
        return make_transcript_payload(
            provider=self.name,
            words=raw.get("words", []),
            language=raw.get("language_code") or language,
            text=raw.get("text"),
            audio_track=audio_track,
            metadata={"model_id": self.model_id},
        )
