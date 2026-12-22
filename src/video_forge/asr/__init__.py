"""Pluggable ASR provider registry and auto-selection."""

from __future__ import annotations

from pathlib import Path

from video_forge.asr.base import ASRProvider
from video_forge.asr.elevenlabs import ElevenLabsProvider
from video_forge.asr.faster_whisper import FasterWhisperProvider
from video_forge.asr.openai_compat import OpenAICompatProvider
from video_forge.asr.srt_import import SrtImportProvider
from video_forge.platform_utils import load_env_value

PROVIDER_NAMES = ("auto", "faster-whisper", "openai", "elevenlabs", "srt")


def resolve_provider_name(preferred: str | None = None) -> str:
    """Resolve `auto` to the best available ASR backend in the current environment."""
    choice = (preferred or load_env_value("VIDEO_FORGE_ASR_PROVIDER") or "auto").strip().lower()
    if choice != "auto":
        if choice not in PROVIDER_NAMES:
            raise ValueError(f"Unknown ASR provider '{choice}'. Choices: {', '.join(PROVIDER_NAMES)}")
        return choice

    # Auto priority: local faster-whisper if installed -> OpenAI compat key -> ElevenLabs key
    try:
        import faster_whisper  # type: ignore  # noqa: F401

        return "faster-whisper"
    except ImportError:
        pass

    if load_env_value("OPENAI_API_KEY"):
        return "openai"
    if load_env_value("ELEVENLABS_API_KEY"):
        return "elevenlabs"

    raise RuntimeError(
        "No ASR backend is configured. Choose one:\n"
        "  1) Local offline:  uv sync --extra local-asr  (faster-whisper)\n"
        "  2) OpenAI/Groq/SiliconFlow API: set OPENAI_API_KEY in .env\n"
        "  3) ElevenLabs Scribe: set ELEVENLABS_API_KEY in .env\n"
        "  4) Existing subtitles: --provider srt --srt <file.srt>"
    )


def get_provider(
    provider: str | None = None,
    *,
    model: str | None = None,
    base_url: str | None = None,
    srt_path: Path | None = None,
) -> ASRProvider:
    """Instantiate the requested (or auto-detected) ASRProvider."""
    resolved = resolve_provider_name(provider)
    if resolved == "faster-whisper":
        return FasterWhisperProvider(model_size=model)
    if resolved == "openai":
        return OpenAICompatProvider(base_url=base_url, model=model)
    if resolved == "elevenlabs":
        return ElevenLabsProvider(model_id=model or "scribe_v1")
    if resolved == "srt":
        return SrtImportProvider(srt_path=srt_path)
    raise ValueError(f"Unsupported ASR provider: {resolved}")
