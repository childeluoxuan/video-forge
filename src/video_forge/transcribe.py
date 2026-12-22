"""Single-file and parallel batch transcription orchestrator with caching and silence guard."""

from __future__ import annotations

import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from video_forge.asr import ASRProvider, get_provider
from video_forge.asr.base import count_audio_tracks, extract_audio_wav, peak_dbfs
from video_forge.schema import transcript_path

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm"}


def find_videos(videos_dir: Path) -> list[Path]:
    """Return sorted video files directly inside `videos_dir`."""
    return sorted(
        p for p in videos_dir.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS
    )


def transcribe_one(
    video: Path,
    edit_dir: Path,
    *,
    provider: ASRProvider | None = None,
    provider_name: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    srt_path: Path | None = None,
    language: str | None = None,
    num_speakers: int | None = None,
    audio_track: int = 0,
    force: bool = False,
    verbose: bool = True,
) -> Path:
    """Transcribe a single video into `<edit_dir>/transcripts/<stem>[.trackN].json`."""
    video = video.resolve()
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")

    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True, exist_ok=True)
    out_path = transcript_path(edit_dir, video.stem, audio_track)

    if out_path.is_file() and not force:
        if verbose:
            print(f"cached: {out_path.name}")
        return out_path

    asr = provider or get_provider(
        provider_name,
        model=model,
        base_url=base_url,
        srt_path=srt_path,
    )

    t0 = time.time()
    if asr.name == "srt":
        payload = asr.transcribe_audio(
            video,
            language=language,
            num_speakers=num_speakers,
            audio_track=audio_track,
            source_video=video,
        )
    else:
        n_tracks = count_audio_tracks(video)
        if n_tracks == 0:
            raise RuntimeError(f"{video.name} has no audio tracks.")
        if audio_track >= n_tracks:
            raise RuntimeError(
                f"Requested --audio-track {audio_track}, but {video.name} only has {n_tracks} track(s)."
            )
        if n_tracks > 1 and verbose:
            print(
                f"  note: {video.name} has {n_tracks} audio tracks, using track {audio_track} "
                f"(--audio-track to change)",
                flush=True,
            )

        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / f"{video.stem}.wav"
            if verbose:
                print(f"  extracting audio from {video.name} (track {audio_track})", flush=True)
            extract_audio_wav(video, wav_path, audio_track=audio_track)

            peak = peak_dbfs(wav_path)
            if peak < -60.0:
                hint = (
                    f" Try --audio-track {' or '.join(str(i) for i in range(n_tracks) if i != audio_track)}."
                    if n_tracks > 1
                    else " Check the source audio."
                )
                raise RuntimeError(
                    f"Track {audio_track} of {video.name} is silent (peak {peak:.1f} dBFS) — "
                    f"skipping transcription.{hint}"
                )

            size_mb = wav_path.stat().st_size / (1024 * 1024)
            if verbose:
                print(
                    f"  transcribing {video.stem}.wav ({size_mb:.1f} MB) via {asr.name}",
                    flush=True,
                )
            payload = asr.transcribe_audio(
                wav_path,
                language=language,
                num_speakers=num_speakers,
                audio_track=audio_track,
                source_video=video,
            )

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    dt = time.time() - t0
    if verbose:
        kb = out_path.stat().st_size / 1024
        n_words = len(payload.get("words", []))
        print(f"  saved: {out_path.name} ({kb:.1f} KB, {n_words} words) in {dt:.1f}s")
    return out_path


def transcribe_batch(
    videos_dir: Path,
    edit_dir: Path,
    *,
    provider_name: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    language: str | None = None,
    num_speakers: int | None = None,
    audio_track: int = 0,
    workers: int = 4,
    force: bool = False,
) -> list[Path]:
    """Batch-transcribe all videos in `videos_dir` with caching and safe concurrency."""
    videos_dir = videos_dir.resolve()
    if not videos_dir.is_dir():
        raise NotADirectoryError(f"Not a directory: {videos_dir}")

    videos = find_videos(videos_dir)
    if not videos:
        raise FileNotFoundError(f"No video files found in {videos_dir}")

    cached = [v for v in videos if not force and transcript_path(edit_dir, v.stem, audio_track).is_file()]
    pending = [v for v in videos if v not in cached]
    print(f"found {len(videos)} videos ({len(cached)} cached, {len(pending)} to transcribe)")
    if not pending:
        return [transcript_path(edit_dir, v.stem, audio_track) for v in videos]

    asr = get_provider(provider_name, model=model, base_url=base_url)
    # Local faster-whisper shares GPU/CPU threads; avoid multi-worker thrashing.
    effective_workers = 1 if asr.name == "faster-whisper" else max(1, workers)
    print(f"transcribing {len(pending)} file(s) with provider={asr.name}, workers={effective_workers}")

    t0 = time.time()
    errors: list[tuple[Path, str]] = []
    results: list[Path] = [transcript_path(edit_dir, v.stem, audio_track) for v in cached]

    with ThreadPoolExecutor(max_workers=effective_workers) as pool:
        futures = {
            pool.submit(
                transcribe_one,
                v,
                edit_dir,
                provider=asr,
                language=language,
                num_speakers=num_speakers,
                audio_track=audio_track,
                force=force,
                verbose=False,
            ): v
            for v in pending
        }
        for fut in as_completed(futures):
            v = futures[fut]
            try:
                out = fut.result()
                results.append(out)
                print(f"  + {v.stem} -> {out.name}")
            except Exception as exc:
                errors.append((v, str(exc)))
                print(f"  x {v.stem} FAILED: {exc}")

    print(f"done in {time.time() - t0:.1f}s")
    if errors:
        summary = "\n".join(f"  {v.name}: {msg}" for v, msg in errors)
        raise RuntimeError(f"{len(errors)} transcription failure(s):\n{summary}")
    return sorted(results)
