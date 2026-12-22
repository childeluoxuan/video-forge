"""Base ASR provider interface and shared audio extraction / silence guard utilities."""

from __future__ import annotations

import array
import math
import subprocess
import wave
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


def count_audio_tracks(video_path: Path) -> int:
    """Return the number of audio streams in a media container."""
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(video_path),
        ],
        capture_output=True,
        text=True,
    )
    return len([ln for ln in out.stdout.splitlines() if ln.strip()])


def peak_dbfs(wav_path: Path) -> float:
    """Compute peak level of a 16-bit PCM WAV file in dBFS (-inf for digital silence)."""
    peak = 0
    with wave.open(str(wav_path), "rb") as w:
        while frames := w.readframes(1 << 16):
            samples = array.array("h", frames)
            if samples:
                peak = max(peak, max(samples), -min(samples))
    return 20.0 * math.log10(peak / 32768.0) if peak > 0 else float("-inf")


def extract_audio_wav(video_path: Path, dest: Path, audio_track: int = 0) -> None:
    """Extract mono 16kHz 16-bit PCM WAV from a specific audio track."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-map",
        f"0:a:{audio_track}",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


class ASRProvider(ABC):
    """Abstract base class for pluggable word-level ASR backends."""

    name: str = "base"

    @abstractmethod
    def transcribe_audio(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
        num_speakers: int | None = None,
        audio_track: int = 0,
        source_video: Path | None = None,
    ) -> dict[str, Any]:
        """Transcribe a mono 16kHz WAV file into the standardized transcript payload."""
