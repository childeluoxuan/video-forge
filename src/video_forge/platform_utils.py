"""Cross-platform utilities for FFmpeg path escaping, font discovery, env loading, and ffprobe."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}  # PQ (HDR10) and HLG


def repo_root() -> Path:
    """Return the package's repository root (parent of src/video_forge if editable)."""
    here = Path(__file__).resolve()
    # src/video_forge/platform_utils.py -> repo root is 3 levels up
    candidate = here.parent.parent.parent
    if (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


def load_env_value(key: str, default: str | None = None, extra_env_dirs: list[Path] | None = None) -> str | None:
    """Resolve an environment variable from OS env, cwd/.env, repo/.env, or extra dirs."""
    val = os.environ.get(key)
    if val is not None and val.strip() != "":
        return val.strip()

    candidates: list[Path] = []
    if extra_env_dirs:
        candidates.extend(d / ".env" for d in extra_env_dirs)
    candidates.extend([Path.cwd() / ".env", repo_root() / ".env"])

    seen: set[Path] = set()
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        try:
            content = resolved.read_text(encoding="utf-8")
        except OSError:
            continue
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                cleaned = v.strip().strip('"').strip("'")
                if cleaned:
                    return cleaned
    return default


def escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape a filesystem path for FFmpeg libass/subtitles filter arguments on any OS.

    On Windows, `C:\\Users\\a\\sub.srt` must become `C\\:/Users/a/sub.srt` inside
    `subtitles='...'` so FFmpeg does not misread `C:` as a filter option separator
    or backslashes as escape sequences.
    """
    posix = Path(path).resolve().as_posix()
    # First escape the filter option value, which FFmpeg parses after the graph.
    option = (
        posix.replace("\\", "\\\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("[", r"\[")
        .replace("]", r"\]")
        .replace(",", r"\,")
        .replace(";", r"\;")
    )
    # Inside the graph's single quotes a backslash is literal. Close the quote,
    # emit an escaped apostrophe, then reopen it, preserving the option escape.
    return option.replace("'", r"'\''")


def format_concat_entry(path: Path | str) -> str:
    """Format a safe `file '...'` line for FFmpeg's concat demuxer across Windows/macOS/Linux."""
    posix = Path(path).resolve().as_posix()
    safe = posix.replace("'", r"'\''")
    return f"file '{safe}'"


def parse_fps(value: str) -> str:
    """Validate and canonicalize an FFmpeg frame rate as an exact rational string."""
    text = str(value).strip()
    if len(text) > 32 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|[0-9]+/[0-9]+)", text):
        raise ValueError("FPS must be a positive number or rational, e.g. 30 or 30000/1001")
    try:
        rate = Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("FPS must be a positive number or rational, e.g. 30 or 30000/1001") from exc
    if rate <= 0:
        raise ValueError("FPS must be greater than zero")
    max_component = 2_147_483_647
    if rate.numerator > max_component or rate.denominator > max_component:
        raise ValueError("FPS precision or magnitude exceeds 32-bit AVRational bounds")
    return f"{rate.numerator}/{rate.denominator}"


@dataclass(frozen=True)
class VideoProbe:
    path: Path
    width: int
    height: int
    displayed_width: int
    displayed_height: int
    rotation: int
    fps: str | None
    duration: float
    color_transfer: str | None
    audio_tracks: int
    video_codec: str | None
    audio_codec: str | None

    @property
    def is_portrait(self) -> bool:
        return self.displayed_height > self.displayed_width

    @property
    def is_hdr(self) -> bool:
        return (self.color_transfer or "").lower() in HDR_TRANSFERS

    @property
    def has_audio(self) -> bool:
        return self.audio_tracks > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "width": self.width,
            "height": self.height,
            "displayed_width": self.displayed_width,
            "displayed_height": self.displayed_height,
            "rotation": self.rotation,
            "is_portrait": self.is_portrait,
            "fps": self.fps,
            "duration": round(self.duration, 3),
            "color_transfer": self.color_transfer,
            "is_hdr": self.is_hdr,
            "audio_tracks": self.audio_tracks,
            "has_audio": self.has_audio,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
        }


def probe_video(video: Path) -> VideoProbe:
    """Run a single ffprobe call and return structured metadata."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,color_transfer:stream_side_data=rotation",
        "-of",
        "json",
        str(video),
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)

    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]

    width = int(v_stream.get("width") or 0) if v_stream else 0
    height = int(v_stream.get("height") or 0) if v_stream else 0

    rotation = 0
    if v_stream:
        for sd in v_stream.get("side_data_list") or []:
            if sd.get("rotation") is not None:
                rotation = int(round(float(sd["rotation"])))
                break

    disp_w, disp_h = (height, width) if (rotation % 360 in (90, 270)) else (width, height)

    fps: str | None = None
    if v_stream:
        for field in ("avg_frame_rate", "r_frame_rate"):
            raw = v_stream.get(field)
            if raw and raw != "0/0":
                try:
                    fps = parse_fps(raw)
                    break
                except ValueError:
                    continue

    duration = 0.0
    if fmt.get("duration") is not None:
        try:
            duration = float(fmt["duration"])
        except (TypeError, ValueError):
            duration = 0.0

    color_transfer = v_stream.get("color_transfer") if v_stream else None
    video_codec = v_stream.get("codec_name") if v_stream else None
    audio_codec = a_streams[0].get("codec_name") if a_streams else None

    return VideoProbe(
        path=video.resolve(),
        width=width,
        height=height,
        displayed_width=disp_w,
        displayed_height=disp_h,
        rotation=rotation,
        fps=fps,
        duration=duration,
        color_transfer=color_transfer,
        audio_tracks=len(a_streams),
        video_codec=video_codec,
        audio_codec=audio_codec,
    )


def find_font_path(prefer_cjk: bool = False, monospace: bool = False) -> Path | None:
    """Locate a usable TrueType/OpenType font across Windows, macOS, and Linux."""
    system = platform.system().lower()
    candidates: list[str] = []

    if system == "windows":
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if prefer_cjk:
            candidates.extend(
                str(win_fonts / name)
                for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc", "YuGothM.ttc")
            )
        if monospace:
            candidates.extend(
                str(win_fonts / name) for name in ("consola.ttf", "lucon.ttf", "cour.ttf")
            )
        candidates.extend(
            str(win_fonts / name)
            for name in ("segoeui.ttf", "arial.ttf", "msyh.ttc", "consola.ttf")
        )
    elif system == "darwin":
        if prefer_cjk:
            candidates.extend(
                [
                    "/System/Library/Fonts/PingFang.ttc",
                    "/System/Library/Fonts/Hiragino Sans GB.ttc",
                    "/System/Library/Fonts/STHeiti Medium.ttc",
                ]
            )
        if monospace:
            candidates.extend(
                [
                    "/System/Library/Fonts/Menlo.ttc",
                    "/System/Library/Fonts/SFNSMono.ttf",
                ]
            )
        candidates.extend(
            [
                "/System/Library/Fonts/Helvetica.ttc",
                "/System/Library/Fonts/PingFang.ttc",
                "/System/Library/Fonts/Menlo.ttc",
            ]
        )
    else:
        if prefer_cjk:
            candidates.extend(
                [
                    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
                    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                ]
            )
        if monospace:
            candidates.extend(
                [
                    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
                ]
            )
        candidates.extend(
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            ]
        )

    for fp in candidates:
        p = Path(fp)
        if p.is_file():
            return p
    return None


def default_subtitle_font_name(prefer_cjk: bool = False) -> str:
    """Return a safe libass font family name for the current OS and script."""
    system = platform.system().lower()
    if prefer_cjk:
        if system == "windows":
            return "Microsoft YaHei"
        if system == "darwin":
            return "PingFang SC"
        return "Noto Sans CJK SC"
    if system == "windows":
        return "Arial"
    if system == "darwin":
        return "Helvetica"
    return "DejaVu Sans"


def contains_cjk(text: str) -> bool:
    """Return True if text contains CJK Unified Ideographs, Hiragana, Katakana, or Hangul."""
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]", text))


def check_environment() -> dict[str, Any]:
    """Inspect local runtime readiness for `video-forge doctor`."""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    ytdlp = shutil.which("yt-dlp")
    node = shutil.which("node")

    ffmpeg_ver = None
    if ffmpeg:
        try:
            r = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, check=True)
            ffmpeg_ver = r.stdout.splitlines()[0] if r.stdout else None
        except Exception:
            ffmpeg_ver = "error"

    faster_whisper_installed = False
    try:
        import faster_whisper  # type: ignore  # noqa: F401

        faster_whisper_installed = True
    except ImportError:
        faster_whisper_installed = False

    return {
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "ffmpeg": ffmpeg or "MISSING",
        "ffmpeg_version": ffmpeg_ver,
        "ffprobe": ffprobe or "MISSING",
        "yt_dlp": ytdlp or "not installed (optional)",
        "node": node or "not installed (optional for HyperFrames/Remotion)",
        "cjk_font": str(find_font_path(prefer_cjk=True) or "not found"),
        "mono_font": str(find_font_path(monospace=True) or "not found"),
        "asr_backends": {
            "faster_whisper": "installed" if faster_whisper_installed else "not installed (uv sync --extra local-asr)",
            "openai_compat": "configured" if load_env_value("OPENAI_API_KEY") else "no OPENAI_API_KEY",
            "elevenlabs": "configured" if load_env_value("ELEVENLABS_API_KEY") else "no ELEVENLABS_API_KEY",
            "srt_import": "always available",
        },
    }
