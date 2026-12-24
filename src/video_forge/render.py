"""EDL-driven video render pipeline.

Order of operations (Hard Rules 1–5):
  1. Per-segment extract: HDR->SDR tonemap (if needed) + uniform target canvas
     (aspect-preserving scale + pad + setsar=1) + color grade + 30ms audio fades + uniform FPS
  2. Lossless `-c copy` concat into base.mp4 (Windows/POSIX safe concat list)
  3. Master SRT build/resolve (output-timeline offsets, CJK/Latin aware, multi-track safe)
  4. Final composite: PTS-shifted overlays (optional x/y/scale) + subtitles LAST
  5. Optional BGM mixing with speech sidechain auto-ducking & fade-in/out
  6. Social-ready two-pass loudnorm (-14 LUFS, -1 dBTP, LRA 11)
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from video_forge.grade import auto_grade_for_clip, get_preset
from video_forge.platform_utils import (
    VideoProbe,
    contains_cjk,
    escape_ffmpeg_filter_path,
    format_concat_entry,
    parse_fps,
    probe_video,
)
from video_forge.schema import load_edl
from video_forge.subtitles import build_master_srt, build_subtitle_force_style

TONEMAP_CHAIN = (
    "zscale=t=linear:npl=100,"
    "format=gbrpf32le,"
    "zscale=p=bt709,"
    "tonemap=tonemap=hable:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv,"
    "format=yuv420p"
)

LOUDNORM_I = -14.0
LOUDNORM_TP = -1.0
LOUDNORM_LRA = 11.0


def parse_resolution(value: str) -> tuple[int, int]:
    """Parse a resolution string like '1920x1080' or '1080x1920' into even (width, height)."""
    m = re.fullmatch(r"\s*(\d{2,5})\s*[xX×]\s*(\d{2,5})\s*", value)
    if not m:
        raise ValueError(f"Invalid resolution '{value}'. Expected WxH such as 1920x1080 or 1080x1920.")
    w, h = int(m.group(1)), int(m.group(2))
    if w < 64 or h < 64:
        raise ValueError(f"Resolution too small: {w}x{h}")
    # Ensure even dimensions for yuv420p / libx264
    w -= w % 2
    h -= h % 2
    return w, h


def resolve_target_canvas(
    first_probe: VideoProbe,
    *,
    draft: bool = False,
    resolution: str | None = None,
) -> tuple[int, int]:
    """Choose a single uniform (width, height) canvas for all segments in the render."""
    if resolution:
        w, h = parse_resolution(resolution)
        if draft:
            # Scale draft to <=720p along short side while preserving aspect ratio
            if w >= h and h > 720:
                scale = 720 / h
                w, h = int(round(w * scale)), 720
            elif h > w and w > 720:
                scale = 720 / w
                w, h = 720, int(round(h * scale))
            w -= w % 2
            h -= h % 2
        return w, h

    if first_probe.is_portrait:
        return (720, 1280) if draft else (1080, 1920)
    return (1280, 720) if draft else (1920, 1080)


def resolve_grade_filter(grade_field: str | None) -> str:
    if not grade_field:
        return ""
    if grade_field == "auto":
        return "__AUTO__"
    if re.fullmatch(r"[a-zA-Z0-9_\-]+", grade_field):
        try:
            return get_preset(grade_field)
        except KeyError:
            print(f"warning: unknown preset '{grade_field}', treating as raw filter")
            return grade_field
    return grade_field


def resolve_path(maybe_path: str, base: Path) -> Path:
    p = Path(maybe_path)
    return p if p.is_absolute() else (base / p).resolve()


def resolve_subtitles_path(maybe_path: str, edit_dir: Path) -> Path:
    candidates = [resolve_path(maybe_path, edit_dir)]
    if not Path(maybe_path).is_absolute():
        candidates.append(Path(maybe_path).resolve())
    for c in candidates:
        if c.is_file():
            return c
    tried = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"Subtitles file in EDL not found (tried {tried}). Fix the path or pass --no-subtitles."
    )


def extract_segment(
    source: Path,
    seg_start: float,
    duration: float,
    grade_filter: str,
    out_path: Path,
    *,
    target_size: tuple[int, int] | None = None,
    probe: VideoProbe | None = None,
    audio_track: int = 0,
    preview: bool = False,
    draft: bool = False,
    rate: str | None = None,
) -> None:
    """Extract one EDL segment with tonemap, uniform canvas pad/SAR, grade, and 30ms audio fades."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    info = probe or probe_video(source)

    if target_size is None:
        target_size = resolve_target_canvas(info, draft=draft)
    tw, th = target_size

    if draft:
        preset, crf = "ultrafast", "28"
    elif preview:
        preset, crf = "medium", "22"
    else:
        preset, crf = "fast", "20"

    # Aspect-preserving fit + centered letterbox/pillarbox pad + square SAR
    # guarantees lossless `concat -c copy` even when mixing 16:9, 9:16, 4:3, and 4K clips.
    canvas_filter = (
        f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
        f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black,"
        "setsar=1"
    )

    vf_parts: list[str] = []
    if info.is_hdr:
        vf_parts.append(TONEMAP_CHAIN)
    vf_parts.append(canvas_filter)
    if grade_filter:
        vf_parts.append(grade_filter)
    vf = ",".join(vf_parts)

    out_rate = rate if rate is not None else (info.fps or "24")
    fade_out_start = max(0.0, duration - 0.03)
    af = f"afade=t=in:st=0:d=0.03,afade=t=out:st={fade_out_start:.3f}:d=0.03"

    if info.has_audio and audio_track < info.audio_tracks:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{seg_start:.3f}",
            "-i",
            str(source),
            "-t",
            f"{duration:.3f}",
            "-map",
            "0:v:0",
            "-map",
            f"0:a:{audio_track}",
            "-vf",
            vf,
            "-af",
            af,
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            crf,
            "-pix_fmt",
            "yuv420p",
            "-r",
            out_rate,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{seg_start:.3f}",
            "-i",
            str(source),
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-t",
            f"{duration:.3f}",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            crf,
            "-pix_fmt",
            "yuv420p",
            "-r",
            out_rate,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]

    res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg segment extract failed for {source.name}:\n{res.stderr[-800:]}")


def extract_all_segments(
    edl: dict[str, Any],
    edit_dir: Path,
    *,
    preview: bool = False,
    draft: bool = False,
    fps: str | None = None,
    resolution: str | None = None,
) -> tuple[list[Path], bool, tuple[int, int]]:
    """Extract all EDL ranges into per-segment MP4s. Returns `(segment_paths, is_portrait, target_size)`."""
    resolved = resolve_grade_filter(edl.get("grade"))
    is_auto = resolved == "__AUTO__"
    clips_dir = edit_dir / ("clips_draft" if draft else ("clips_preview" if preview else "clips_graded"))
    clips_dir.mkdir(parents=True, exist_ok=True)

    ranges = edl["ranges"]
    sources = edl["sources"]
    default_track = int(edl.get("audio_track", 0))

    probe_cache: dict[Path, VideoProbe] = {}

    def get_probe(p: Path) -> VideoProbe:
        if p not in probe_cache:
            probe_cache[p] = probe_video(p)
        return probe_cache[p]

    first_src = resolve_path(sources[ranges[0]["source"]], edit_dir)
    first_probe = get_probe(first_src)

    eff_res = resolution or edl.get("resolution")
    target_size = resolve_target_canvas(first_probe, draft=draft, resolution=eff_res)
    is_portrait = target_size[1] > target_size[0]
    out_rate = parse_fps(str(fps)) if fps is not None else (first_probe.fps or "24")

    print(
        f"extracting {len(ranges)} segment(s) -> {clips_dir.name}/  "
        f"{target_size[0]}x{target_size[1]} @ {out_rate} fps"
        f"{' (forced)' if fps is not None else ' (from source)'}"
    )
    seg_paths: list[Path] = []
    for i, r in enumerate(ranges):
        src_name = r["source"]
        src_path = resolve_path(sources[src_name], edit_dir)
        info = get_probe(src_path)
        start = float(r["start"])
        end = float(r["end"])
        duration = end - start
        track = int(r.get("audio_track", default_track))
        out_path = clips_dir / f"seg_{i:02d}_{src_name}.mp4"

        if is_auto:
            seg_filter, _ = auto_grade_for_clip(src_path, start=start, duration=duration)
        else:
            seg_filter = resolved

        note = r.get("beat") or r.get("note") or ""
        print(f"  [{i:02d}] {src_name}  {start:7.2f}-{end:7.2f}  ({duration:5.2f}s)  {note}")
        extract_segment(
            src_path,
            start,
            duration,
            seg_filter,
            out_path,
            target_size=target_size,
            probe=info,
            audio_track=track,
            preview=preview,
            draft=draft,
            rate=out_rate,
        )
        seg_paths.append(out_path)

    return seg_paths, is_portrait, target_size


def concat_segments(segment_paths: list[Path], out_path: Path, edit_dir: Path) -> None:
    """Lossless concat via FFmpeg concat demuxer with cross-platform safe paths."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    concat_list = edit_dir / "_concat.txt"
    concat_list.write_text(
        "\n".join(format_concat_entry(p) for p in segment_paths) + "\n",
        encoding="utf-8",
    )
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
        print(f"concat -> {out_path.name}")
        res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg concat failed:\n{res.stderr[-800:]}")
    finally:
        concat_list.unlink(missing_ok=True)


def mix_background_music(
    video_path: Path,
    music_cfg: dict[str, Any],
    out_path: Path,
    edit_dir: Path,
) -> None:
    """Mix background music with optional sidechain speech ducking and smooth fade-in/out."""
    music_file = resolve_path(music_cfg["file"], edit_dir)
    if not music_file.is_file():
        raise FileNotFoundError(f"Background music file not found: {music_file}")

    vid_dur = max(0.1, probe_video(video_path).duration)
    volume_db = float(music_cfg.get("volume_db", -16.0))
    fade_in = max(0.0, float(music_cfg.get("fade_in", 0.8)))
    fade_out = max(0.0, float(music_cfg.get("fade_out", 1.5)))
    ducking = bool(music_cfg.get("ducking", True))
    loop = bool(music_cfg.get("loop", True))

    fade_out_start = max(0.0, vid_dur - fade_out)
    bgm_chain = f"[1:a]atrim=0:{vid_dur:.3f},asetpts=PTS-STARTPTS,volume={volume_db:.1f}dB"
    if fade_in > 0:
        bgm_chain += f",afade=t=in:st=0:d={fade_in:.2f}"
    if fade_out > 0:
        bgm_chain += f",afade=t=out:st={fade_out_start:.3f}:d={fade_out:.2f}"
    bgm_chain += "[bgm]"

    if ducking:
        # Sidechain-compress BGM whenever speech is present, then mix cleanly
        filter_complex = (
            f"{bgm_chain};"
            "[0:a]asplit=2[voice_sc][voice_mix];"
            "[bgm][voice_sc]sidechaincompress=threshold=0.03:ratio=6:attack=25:release=350[bgm_ducked];"
            "[voice_mix][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
        )
    else:
        filter_complex = (
            f"{bgm_chain};"
            "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
        )

    cmd = ["ffmpeg", "-y", "-i", str(video_path)]
    if loop:
        cmd += ["-stream_loop", "-1"]
    cmd += [
        "-i",
        str(music_file),
        "-filter_complex",
        filter_complex,
        "-map",
        "0:v:0",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    print(f"mixing BGM -> {music_file.name} (vol={volume_db:+.1f}dB, ducking={'on' if ducking else 'off'})")
    res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg BGM mix failed:\n{res.stderr[-800:]}")


def measure_loudness(video_path: Path) -> dict[str, str] | None:
    filter_str = f"loudnorm=I={LOUDNORM_I}:TP={LOUDNORM_TP}:LRA={LOUDNORM_LRA}:print_format=json"
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-nostats",
        "-i",
        str(video_path),
        "-af",
        filter_str,
        "-vn",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    stderr = proc.stderr
    start = stderr.rfind("{")
    end = stderr.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        data = json.loads(stderr[start : end + 1])
    except json.JSONDecodeError:
        return None
    needed = {"input_i", "input_tp", "input_lra", "input_thresh", "target_offset"}
    return data if needed.issubset(data.keys()) else None


def apply_loudnorm_two_pass(input_path: Path, output_path: Path, *, fast_one_pass: bool = False) -> bool:
    if fast_one_pass:
        filter_str = f"loudnorm=I={LOUDNORM_I}:TP={LOUDNORM_TP}:LRA={LOUDNORM_LRA}"
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-nostats",
            "-i",
            str(input_path),
            "-c:v",
            "copy",
            "-af",
            filter_str,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        print(f"  loudnorm (1-pass) -> {output_path.name}")
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return True

    print(f"  loudnorm pass 1: measuring {input_path.name}")
    m = measure_loudness(input_path)
    if m is None:
        print("  loudnorm measurement failed -> falling back to 1-pass")
        return apply_loudnorm_two_pass(input_path, output_path, fast_one_pass=True)

    if str(m.get("input_i", "")).lower() in ("-inf", "inf", "nan"):
        print("  audio is silent (-inf LUFS) -> skipping loudnorm")
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(input_path), "-c", "copy", str(output_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        return False

    print(f"    measured: I={m['input_i']} LUFS  TP={m['input_tp']} dBTP  LRA={m['input_lra']} LU")
    filter_str = (
        f"loudnorm=I={LOUDNORM_I}:TP={LOUDNORM_TP}:LRA={LOUDNORM_LRA}"
        f":measured_I={m['input_i']}"
        f":measured_TP={m['input_tp']}"
        f":measured_LRA={m['input_lra']}"
        f":measured_thresh={m['input_thresh']}"
        f":offset={m['target_offset']}"
        f":linear=true"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-nostats",
        "-i",
        str(input_path),
        "-c:v",
        "copy",
        "-af",
        filter_str,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    print(f"  loudnorm pass 2: normalizing -> {output_path.name}")
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return True


def build_final_composite(
    base_path: Path,
    overlays: list[dict[str, Any]],
    subtitles_path: Path | None,
    out_path: Path,
    edit_dir: Path,
    *,
    force_style: str,
) -> None:
    """Final pass: base -> PTS-shifted overlays -> subtitles LAST -> out."""
    has_overlays = bool(overlays)
    has_subs = subtitles_path is not None and subtitles_path.is_file()

    if not has_overlays and not has_subs:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(base_path), "-c", "copy", str(out_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        return

    inputs: list[str] = ["-i", str(base_path)]
    for ov in overlays:
        ov_path = resolve_path(ov["file"], edit_dir)
        if not ov_path.is_file():
            raise FileNotFoundError(f"Overlay file not found: {ov_path}")
        inputs += ["-i", str(ov_path)]

    filter_parts: list[str] = []
    for idx, ov in enumerate(overlays, start=1):
        t = float(ov["start_in_output"])
        chain = f"[{idx}:v]setpts=PTS-STARTPTS+{t}/TB"
        if ov.get("scale"):
            chain += f",scale={ov['scale']}"
        filter_parts.append(f"{chain}[a{idx}]")

    current = "[0:v]"
    for idx, ov in enumerate(overlays, start=1):
        t = float(ov["start_in_output"])
        end = t + float(ov["duration"])
        x = ov.get("x", 0)
        y = ov.get("y", 0)
        next_label = f"[v{idx}]"
        filter_parts.append(
            f"{current}[a{idx}]overlay=x={x}:y={y}:enable='between(t,{t:.3f},{end:.3f})'{next_label}"
        )
        current = next_label

    if has_subs and subtitles_path is not None:
        subs_escaped = escape_ffmpeg_filter_path(subtitles_path)
        filter_parts.append(
            f"{current}subtitles='{subs_escaped}':force_style='{force_style}'[outv]"
        )
        out_label = "[outv]"
    else:
        filter_parts.append(f"{current}null[outv]")
        out_label = "[outv]"

    filter_complex = ";".join(filter_parts)
    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        out_label,
        "-map",
        "0:a",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    print(f"compositing -> {out_path.name} (overlays={len(overlays)}, subtitles={'yes' if has_subs else 'no'})")
    res = subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg composite failed:\n{res.stderr[-1000:]}")


def render_edl(
    edl_path: Path,
    out_path: Path,
    *,
    preview: bool = False,
    draft: bool = False,
    build_subtitles: bool = False,
    no_subtitles: bool = False,
    subtitle_style: str = "auto",
    font_name: str | None = None,
    font_size: int | None = None,
    margin_v: int | None = None,
    no_loudnorm: bool = False,
    fps: str | None = None,
    resolution: str | None = None,
) -> Path:
    """Execute the full render pipeline from an EDL JSON file."""
    edl_path = edl_path.resolve()
    edl = load_edl(edl_path)
    edit_dir = edl_path.parent
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    seg_paths, is_portrait, _target_size = extract_all_segments(
        edl, edit_dir, preview=preview, draft=draft, fps=fps, resolution=resolution
    )

    base_name = "base_draft.mp4" if draft else ("base_preview.mp4" if preview else "base.mp4")
    base_path = edit_dir / base_name
    concat_segments(seg_paths, base_path, edit_dir)

    sub_opts = edl.get("subtitle_options") or {}
    eff_sub_style = edl.get("subtitle_style") or subtitle_style
    eff_font_name = font_name or sub_opts.get("font_name")
    eff_font_size = font_size if font_size is not None else sub_opts.get("font_size")
    eff_margin_v = margin_v if margin_v is not None else sub_opts.get("margin_v")
    eff_upper = sub_opts.get("uppercase")

    subs_path: Path | None = None
    has_cjk = False
    if not no_subtitles:
        if build_subtitles:
            subs_path = edit_dir / "master.srt"
            subs_path, has_cjk = build_master_srt(
                edl, edit_dir, subs_path, style=eff_sub_style, uppercase=eff_upper
            )
            if subs_path.stat().st_size == 0:
                # An empty generated SRT has no stream for the subtitles filter.
                subs_path = None
        elif edl.get("subtitles"):
            subs_path = resolve_subtitles_path(edl["subtitles"], edit_dir)
            has_cjk = contains_cjk(subs_path.read_text(encoding="utf-8", errors="ignore")[:2000])

    force_style = build_subtitle_force_style(
        is_portrait=is_portrait,
        prefer_cjk=has_cjk,
        style=eff_sub_style,
        font_name=eff_font_name,
        font_size=eff_font_size,
        margin_v=eff_margin_v,
    )

    overlays = edl.get("overlays") or []
    music_cfg = edl.get("music")

    # Stage 4: Composite -> Stage 5: Optional BGM -> Stage 6: Optional Loudnorm
    tmp_files: list[Path] = []
    try:
        need_post = bool(music_cfg) or (not no_loudnorm)
        comp_out = out_path.with_suffix(".comp.mp4") if need_post else out_path
        if comp_out != out_path:
            tmp_files.append(comp_out)
        build_final_composite(base_path, overlays, subs_path, comp_out, edit_dir, force_style=force_style)

        current_media = comp_out
        if music_cfg:
            bgm_out = out_path.with_suffix(".bgm.mp4") if (not no_loudnorm) else out_path
            if bgm_out != out_path:
                tmp_files.append(bgm_out)
            mix_background_music(current_media, music_cfg, bgm_out, edit_dir)
            current_media = bgm_out

        if not no_loudnorm:
            print("loudness normalization -> -14 LUFS / -1 dBTP / LRA 11")
            apply_loudnorm_two_pass(current_media, out_path, fast_one_pass=draft)
    finally:
        for tf in tmp_files:
            tf.unlink(missing_ok=True)

    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"done: {out_path} ({size_mb:.2f} MB)")
    return out_path
