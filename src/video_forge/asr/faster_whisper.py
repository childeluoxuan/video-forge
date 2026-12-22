"""Local offline faster-whisper ASR backend with word-level timestamps and VAD."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from video_forge.asr.base import ASRProvider
from video_forge.platform_utils import load_env_value
from video_forge.schema import make_transcript_payload


class FasterWhisperProvider(ASRProvider):
    name = "faster-whisper"

    def __init__(
        self,
        model_size: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
    ) -> None:
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Install it with:\n"
                "  uv sync --extra local-asr\n"
                "or:\n"
                "  pip install 'video-forge[local-asr]'"
            ) from exc

        self.model_size = model_size or load_env_value("FASTER_WHISPER_MODEL") or "small"
        self.device = device or load_env_value("FASTER_WHISPER_DEVICE") or "auto"
        self.compute_type = compute_type or load_env_value("FASTER_WHISPER_COMPUTE_TYPE") or "auto"
        self._model = WhisperModel(
            self.model_size,
            device=self.device,
            compute_type=self.compute_type,
        )

    def transcribe_audio(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
        num_speakers: int | None = None,
        audio_track: int = 0,
        source_video: Path | None = None,
    ) -> dict[str, Any]:
        segments, info = self._model.transcribe(
            str(audio_path),
            language=language,
            word_timestamps=True,
            vad_filter=True,
            condition_on_previous_text=True,
        )
        words: list[dict[str, Any]] = []
        full_texts: list[str] = []
        for seg in segments:
            if seg.text:
                full_texts.append(seg.text.strip())
            if seg.words:
                for w in seg.words:
                    tok = (w.word or "").strip()
                    if not tok:
                        continue
                    words.append(
                        {
                            "text": tok,
                            "start": float(w.start),
                            "end": float(w.end),
                            "type": "word",
                        }
                    )
            elif seg.text and seg.text.strip():
                words.append(
                    {
                        "text": seg.text.strip(),
                        "start": float(seg.start),
                        "end": float(seg.end),
                        "type": "word",
                    }
                )

        detected_lang = getattr(info, "language", None) or language
        return make_transcript_payload(
            provider=self.name,
            words=words,
            language=detected_lang,
            text=" ".join(full_texts),
            audio_track=audio_track,
            metadata={"model": self.model_size, "device": self.device},
        )
