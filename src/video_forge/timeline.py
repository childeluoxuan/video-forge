"""Filmstrip + RMS waveform + word-label timeline PNG generator (range mode AND full --edl mode)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from video_forge.platform_utils import contains_cjk, find_font_path
from video_forge.schema import load_edl, resolve_transcript_path, transcript_keys

BG = (18, 18, 22)
PANEL = (28, 28, 34)
FG = (235, 235, 235)
DIM = (120, 120, 132)
ACCENT = (255, 140, 60)
SILENCE = (50, 80, 120, 120)
WAVE = (140, 180, 255)
SEG_PALETTE = [
    (68, 128, 210),
    (72, 168, 138),
    (218, 132, 68),
    (160, 110, 210),
    (204, 96, 128),
]


def load_font(size: int, *, prefer_cjk: bool = False, monospace: bool = False) -> ImageFont.ImageFont:
    fp = find_font_path(prefer_cjk=prefer_cjk, monospace=monospace)
    if fp is not None:
        try:
            return ImageFont.truetype(str(fp), size)
        except Exception:
            pass
    return ImageFont.load_default()


def extract_frames(video: Path, start: float, end: float, n: int, dest_dir: Path) -> list[Path]:
    """Extract N evenly spaced JPEG frames across [start, end]."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    n = max(1, n)
    # Nudge the final sample slightly inside `end` so seeking to exact EOF still decodes a frame.
    safe_end = max(start, end - 0.05) if (end - start) > 0.1 else end
    times = [(start + safe_end) / 2.0] if n == 1 else [start + i * (safe_end - start) / (n - 1) for i in range(n)]

    paths: list[Path] = []
    for i, t in enumerate(times):
        out = dest_dir / f"f_{i:03d}.jpg"
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(0.0, t):.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-q:v",
            "4",
            "-vf",
            "scale=320:-2",
            str(out),
        ]
        subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if out.is_file() and out.stat().st_size > 0:
            paths.append(out)
    return paths


def compute_envelope(video: Path, start: float, end: float, samples: int = 2000) -> np.ndarray:
    """Extract audio for [start, end] and compute a normalized RMS envelope using wave + numpy."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav = Path(f.name)
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(0.0, start):.3f}",
            "-i",
            str(video),
            "-t",
            f"{max(0.05, end - start):.3f}",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav),
        ]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode != 0 or not wav.is_file() or wav.stat().st_size == 0:
            return np.zeros(samples, dtype=np.float32)

        with wave.open(str(wav), "rb") as w:
            frames = w.readframes(w.getnframes())
        pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if pcm.size == 0:
            return np.zeros(samples, dtype=np.float32)

        window = max(1, pcm.size // samples)
        usable = (pcm.size // window) * window
        env = np.sqrt(np.mean(pcm[:usable].reshape(-1, window) ** 2, axis=1))
        if env.size < samples:
            env = np.pad(env, (0, samples - env.size))
        elif env.size > samples:
            env = env[:samples]
        max_v = float(env.max())
        if max_v > 0:
            env = env / max_v
        return env
    finally:
        wav.unlink(missing_ok=True)


def words_in_range(transcript_file: Path | None, start: float, end: float) -> list[dict[str, Any]]:
    if transcript_file is None or not transcript_file.is_file():
        return []
    data = json.loads(transcript_file.read_text(encoding="utf-8"))
    out: list[dict[str, Any]] = []
    for w in data.get("words", []):
        ws, we = w.get("start"), w.get("end")
        if ws is None or we is None:
            continue
        if float(we) <= start or float(ws) >= end:
            continue
        out.append(w)
    return out


def find_silences(
    words: list[dict[str, Any]],
    start: float,
    end: float,
    threshold: float = 0.4,
) -> list[tuple[float, float]]:
    gaps: list[tuple[float, float]] = []
    prev_end = start
    for w in words:
        if w.get("type") == "spacing":
            continue
        ws = max(start, float(w.get("start", start)))
        if ws - prev_end >= threshold:
            gaps.append((prev_end, ws))
        prev_end = max(prev_end, float(w.get("end", ws)))
    if end - prev_end >= threshold:
        gaps.append((prev_end, end))
    return gaps


def render_timeline(
    video: Path,
    start: float,
    end: float,
    out_path: Path,
    *,
    n_frames: int = 10,
    transcript: Path | None = None,
) -> Path:
    """Render a filmstrip + waveform + word-label PNG for `[start, end]`."""
    video = video.resolve()
    if end <= start:
        raise ValueError(f"end ({end}) must be > start ({start})")

    if transcript is None:
        edit_dir = video.parent / "edit"
        key = transcript_keys(edit_dir, [video])[video]
        transcript = resolve_transcript_path(edit_dir, key)

    words = words_in_range(transcript, start, end)
    has_cjk = contains_cjk("".join((w.get("text") or "") for w in words[:40]))

    with tempfile.TemporaryDirectory() as tmp:
        frame_paths = extract_frames(video, start, end, n_frames, Path(tmp))
        if not frame_paths:
            raise RuntimeError(f"Failed to extract frames from {video}")

        frame_h = 180
        filmstrip_y = 50
        wave_y = filmstrip_y + frame_h + 26
        wave_h = 210
        label_y = wave_y + wave_h + 10
        canvas_height = label_y + 62

        imgs: list[Image.Image] = []
        for fp in frame_paths:
            img = Image.open(fp).convert("RGB")
            new_w = max(1, int(frame_h * (img.width / max(1, img.height))))
            imgs.append(img.resize((new_w, frame_h), Image.LANCZOS))

        total_frame_w = sum(im.width for im in imgs) + (len(imgs) - 1) * 4
        canvas_width = max(1600, min(2400, total_frame_w + 100))

        canvas = Image.new("RGB", (canvas_width, canvas_height), BG)
        draw = ImageDraw.Draw(canvas, "RGBA")

        header_font = load_font(20, prefer_cjk=has_cjk, monospace=not has_cjk)
        label_font = load_font(14, prefer_cjk=has_cjk, monospace=not has_cjk)
        small_font = load_font(12, prefer_cjk=has_cjk, monospace=not has_cjk)

        draw.text(
            (50, 12),
            f"{video.name}   {start:.2f}s -> {end:.2f}s   ({end - start:.2f}s, {len(imgs)} frames)",
            fill=FG,
            font=header_font,
        )

        strip_width = canvas_width - 100
        if total_frame_w <= strip_width:
            cursor = 50
            for im in imgs:
                canvas.paste(im, (cursor, filmstrip_y))
                cursor += im.width + 4
            draw_width = max(1, cursor - 54)
        else:
            scale = strip_width / total_frame_w
            new_h = max(1, int(frame_h * scale))
            cursor = 50
            for im in imgs:
                new_w = max(1, int(im.width * scale))
                canvas.paste(
                    im.resize((new_w, new_h), Image.LANCZOS),
                    (cursor, filmstrip_y + (frame_h - new_h) // 2),
                )
                cursor += new_w + max(2, int(4 * scale))
            draw_width = max(1, cursor - 50)

        strip_x0 = 50
        strip_x1 = 50 + draw_width
        strip_span = max(1, strip_x1 - strip_x0)

        def time_to_x(t: float) -> int:
            frac = (t - start) / max(1e-6, end - start)
            return int(strip_x0 + max(0.0, min(1.0, frac)) * strip_span)

        draw.rectangle((strip_x0, wave_y, strip_x1, wave_y + wave_h), fill=PANEL)

        silences = find_silences(words, start, end, threshold=0.4) if words else []
        for a, b in silences:
            draw.rectangle((time_to_x(a), wave_y, time_to_x(b), wave_y + wave_h), fill=SILENCE)

        env = compute_envelope(video, start, end, samples=max(strip_span, 200))
        mid_y = wave_y + wave_h // 2
        max_amp = wave_h // 2 - 8
        pts_top: list[tuple[int, int]] = []
        pts_bot: list[tuple[int, int]] = []
        denom = max(1, len(env) - 1)
        for i, v in enumerate(env):
            xi = strip_x0 + int(i * strip_span / denom)
            amp = int(float(v) * max_amp)
            pts_top.append((xi, mid_y - amp))
            pts_bot.append((xi, mid_y + amp))
        if pts_top:
            draw.line(pts_top, fill=WAVE, width=1)
            draw.line(pts_bot, fill=WAVE, width=1)
            draw.polygon(pts_top + list(reversed(pts_bot)), fill=(*WAVE, 60))

        last_label_x = -9999
        for w in words:
            if w.get("type", "word") != "word":
                continue
            ws, we = w.get("start"), w.get("end")
            text = (w.get("text") or "").strip()
            if not text or ws is None or we is None or (float(we) - float(ws)) < 0.04:
                continue
            cx = (time_to_x(float(ws)) + time_to_x(float(we))) // 2
            if cx - last_label_x < 28:
                continue
            draw.line((cx, wave_y - 4, cx, wave_y), fill=DIM, width=1)
            draw.text((cx + 2, wave_y - 20), text, fill=FG, font=small_font)
            last_label_x = cx

        ruler_y = wave_y + wave_h + 2
        n_ticks = 6
        for i in range(n_ticks + 1):
            frac = i / n_ticks
            t = start + frac * (end - start)
            xi = strip_x0 + int(frac * strip_span)
            draw.line((xi, ruler_y, xi, ruler_y + 6), fill=DIM, width=1)
            draw.text((xi - 20, ruler_y + 8), f"{t:.2f}s", fill=DIM, font=label_font)

        if silences:
            draw.text(
                (strip_x0, label_y + 30),
                f"shaded bands = silences >= 400ms ({len(silences)} gap(s))",
                fill=DIM,
                font=label_font,
            )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_path, "PNG", optimize=True)
        return out_path


def render_edl_timeline(edl_path: Path, out_path: Path) -> Path:
    """Render a full-project visual timeline overview PNG from an `edl.json`."""
    edl = load_edl(edl_path)
    ranges = edl["ranges"]
    overlays = edl.get("overlays") or []

    total_dur = sum(float(r["end"]) - float(r["start"]) for r in ranges)
    total_dur = max(0.1, total_dur)

    sample_text = " ".join(str(r.get("beat", "")) + str(r.get("quote", "")) for r in ranges)
    has_cjk = contains_cjk(sample_text)

    width = 1800
    height = 380
    pad_x = 60
    bar_w = width - 2 * pad_x

    canvas = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(canvas, "RGBA")

    title_font = load_font(22, prefer_cjk=has_cjk, monospace=not has_cjk)
    label_font = load_font(14, prefer_cjk=has_cjk, monospace=not has_cjk)
    small_font = load_font(12, prefer_cjk=has_cjk, monospace=not has_cjk)

    draw.text(
        (pad_x, 18),
        f"EDL Overview: {edl_path.name}   ({len(ranges)} segments, {len(overlays)} overlays, total {total_dur:.2f}s)",
        fill=FG,
        font=title_font,
    )

    def t_to_x(t: float) -> int:
        return int(pad_x + (t / total_dur) * bar_w)

    # Track 1: Overlays
    ov_y, ov_h = 75, 44
    draw.text((pad_x, ov_y - 20), "OVERLAYS", fill=DIM, font=small_font)
    draw.rectangle((pad_x, ov_y, pad_x + bar_w, ov_y + ov_h), fill=PANEL)
    for i, ov in enumerate(overlays):
        t0 = float(ov["start_in_output"])
        t1 = min(total_dur, t0 + float(ov["duration"]))
        x0, x1 = t_to_x(t0), max(t_to_x(t0) + 4, t_to_x(t1))
        draw.rectangle((x0, ov_y + 4, x1, ov_y + ov_h - 4), fill=(*ACCENT, 210), outline=FG)
        label = Path(ov["file"]).parent.name or f"ov_{i+1}"
        if x1 - x0 > 45:
            draw.text((x0 + 6, ov_y + 13), label, fill=BG, font=small_font)

    # Track 2: Video/Audio segments
    seg_y, seg_h = 160, 95
    draw.text((pad_x, seg_y - 20), "SEGMENTS (cut boundaries marked in orange)", fill=DIM, font=small_font)
    draw.rectangle((pad_x, seg_y, pad_x + bar_w, seg_y + seg_h), fill=PANEL)

    source_colors: dict[str, tuple[int, int, int]] = {}
    cursor = 0.0
    for idx, r in enumerate(ranges):
        src = str(r["source"])
        if src not in source_colors:
            source_colors[src] = SEG_PALETTE[len(source_colors) % len(SEG_PALETTE)]
        dur = float(r["end"]) - float(r["start"])
        x0 = t_to_x(cursor)
        x1 = max(x0 + 2, t_to_x(cursor + dur))
        color = source_colors[src]

        draw.rectangle((x0 + 1, seg_y + 4, x1 - 1, seg_y + seg_h - 4), fill=(*color, 215))
        if idx > 0:
            draw.line((x0, seg_y - 6, x0, seg_y + seg_h + 6), fill=ACCENT, width=2)

        if x1 - x0 > 55:
            beat = str(r.get("beat") or f"#{idx:02d}")
            draw.text((x0 + 6, seg_y + 12), f"{beat}", fill=FG, font=label_font)
            draw.text((x0 + 6, seg_y + 34), f"{src} ({dur:.1f}s)", fill=(230, 230, 235), font=small_font)
            draw.text((x0 + 6, seg_y + 56), f"{r['start']:.1f}-{r['end']:.1f}s", fill=(210, 210, 220), font=small_font)
        cursor += dur

    # Time ruler
    ruler_y = seg_y + seg_h + 14
    n_ticks = 8
    for i in range(n_ticks + 1):
        frac = i / n_ticks
        t = frac * total_dur
        xi = pad_x + int(frac * bar_w)
        draw.line((xi, ruler_y, xi, ruler_y + 8), fill=DIM, width=1)
        draw.text((xi - 18, ruler_y + 12), f"{t:.1f}s", fill=DIM, font=label_font)

    # Legend
    leg_y = ruler_y + 44
    grade = edl.get("grade") or "none"
    subs = edl.get("subtitles") or "(none)"
    draw.text(
        (pad_x, leg_y),
        f"grade: {grade}   |   subtitles: {subs}",
        fill=DIM,
        font=label_font,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, "PNG", optimize=True)
    return out_path
