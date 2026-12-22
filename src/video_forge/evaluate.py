"""Automated Self-Eval for rendered videos: cut snapshots, ebur128 loudness, duration check, and HTML report."""

from __future__ import annotations

import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from video_forge.platform_utils import probe_video
from video_forge.schema import load_edl
from video_forge.timeline import render_edl_timeline, render_timeline


def measure_ebur128(video: Path) -> dict[str, float | None]:
    """Run ffmpeg ebur128 filter and parse integrated loudness (LUFS), LRA, and true peak (dBTP)."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(video),
        "-af",
        "ebur128=peak=true",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    stderr = proc.stderr

    def _extract(pattern: str) -> float | None:
        matches = re.findall(pattern, stderr)
        if not matches:
            return None
        try:
            return float(matches[-1])
        except ValueError:
            return None

    return {
        "integrated_lufs": _extract(r"Integrated loudness:\s*\n\s*I:\s*([\-0-9.]+)\s*LUFS"),
        "lra_lu": _extract(r"Loudness range:\s*\n\s*LRA:\s*([\-0-9.]+)\s*LU"),
        "true_peak_dbtp": _extract(r"True peak:\s*\n\s*Peak:\s*([\-0-9.]+)\s*dBFS"),
    }


def _render_html_report(report: dict[str, Any], report_dir: Path) -> Path:
    """Generate a clean, offline-viewable dark-mode HTML QC report."""
    passed = report["passed"]
    badge_bg = "#14532d" if passed else "#7f1d1d"
    badge_fg = "#86efac" if passed else "#fca5a5"
    badge_txt = "PASSED" if passed else f"WARNINGS ({len(report['warnings'])})"

    dur = report["duration"]
    loud = report["loudness"]
    lufs_str = f"{loud['integrated_lufs']:.1f} LUFS" if loud.get("integrated_lufs") is not None else "N/A"
    lra_str = f"{loud['lra_lu']:.1f} LU" if loud.get("lra_lu") is not None else "N/A"
    peak_str = f"{loud['true_peak_dbtp']:.1f} dBTP" if loud.get("true_peak_dbtp") is not None else "N/A"

    warn_html = ""
    if report["warnings"]:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in report["warnings"])
        warn_html = f'<section class="card warn"><h2>Warnings</h2><ul>{items}</ul></section>'

    snap_cards: list[str] = []
    for sp in report["snapshots"]:
        p = Path(sp)
        try:
            rel = p.relative_to(report_dir).as_posix()
        except ValueError:
            rel = p.name
        snap_cards.append(
            f'<figure class="snap"><figcaption>{html.escape(p.name)}</figcaption>'
            f'<img src="{html.escape(rel)}" alt="{html.escape(p.name)}" loading="lazy"></figure>'
        )

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>video-forge QC Report</title>
<style>
  :root {{ --bg:#0d1016; --card:#161b24; --border:#262e3d; --fg:#e6edf3; --dim:#8b949e; --accent:#ff8c3c; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:28px; background:var(--bg); color:var(--fg); font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
  .wrap {{ max-width:1280px; margin:0 auto; }}
  header {{ display:flex; align-items:center; justify-content:space-between; gap:16px; margin-bottom:20px; }}
  h1 {{ margin:0; font-size:20px; letter-spacing:-0.01em; }}
  h2 {{ margin:0 0 12px; font-size:15px; color:var(--dim); text-transform:uppercase; letter-spacing:.06em; }}
  .badge {{ padding:5px 12px; border-radius:999px; font-weight:700; font-size:12px; background:{badge_bg}; color:{badge_fg}; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:12px; margin-bottom:20px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; margin-bottom:16px; }}
  .metric-k {{ font-size:12px; color:var(--dim); }}
  .metric-v {{ font-size:20px; font-weight:700; margin-top:4px; }}
  .metric-sub {{ font-size:12px; color:var(--dim); margin-top:2px; }}
  .warn {{ border-color:#7f1d1d; background:#1f1215; }}
  .warn ul {{ margin:0; padding-left:18px; color:#fca5a5; }}
  .snap {{ margin:0 0 16px; background:var(--card); border:1px solid var(--border); border-radius:10px; padding:12px; }}
  .snap figcaption {{ font-family:ui-monospace,Consolas,monospace; font-size:12px; color:var(--accent); margin-bottom:8px; }}
  .snap img {{ width:100%; height:auto; border-radius:6px; display:block; }}
  .path {{ font-family:ui-monospace,Consolas,monospace; font-size:12px; color:var(--dim); word-break:break-all; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>video-forge Self-Eval Report</h1>
      <div class="path">{html.escape(report['video'])}</div>
    </div>
    <span class="badge">{badge_txt}</span>
  </header>

  <div class="grid">
    <div class="card">
      <div class="metric-k">Duration</div>
      <div class="metric-v">{dur['actual_s']:.2f}s</div>
      <div class="metric-sub">expected {dur['expected_s']:.2f}s (diff {dur['diff_s']:.2f}s)</div>
    </div>
    <div class="card">
      <div class="metric-k">Video Spec</div>
      <div class="metric-v">{html.escape(str(report['resolution']))}</div>
      <div class="metric-sub">fps: {html.escape(str(report['fps']))}</div>
    </div>
    <div class="card">
      <div class="metric-k">Integrated Loudness</div>
      <div class="metric-v">{lufs_str}</div>
      <div class="metric-sub">target -14.0 LUFS · LRA {lra_str}</div>
    </div>
    <div class="card">
      <div class="metric-k">True Peak</div>
      <div class="metric-v">{peak_str}</div>
      <div class="metric-sub">ceiling <= -1.0 dBTP</div>
    </div>
  </div>

  {warn_html}

  <section>
    <h2>Visual Verification Snapshots ({len(snap_cards)})</h2>
    {"".join(snap_cards)}
  </section>
</div>
</body>
</html>
"""
    html_path = report_dir / "eval_report.html"
    html_path.write_text(doc, encoding="utf-8")
    return html_path


def evaluate_render(
    video: Path,
    edl_path: Path,
    *,
    out_dir: Path | None = None,
    window_s: float = 1.5,
    write_html: bool = True,
) -> dict[str, Any]:
    """Run automated post-render QC and save cut-boundary PNGs, JSON report, and HTML report."""
    video = video.resolve()
    edl_path = edl_path.resolve()
    edl = load_edl(edl_path)
    info = probe_video(video)

    expected_dur = sum(float(r["end"]) - float(r["start"]) for r in edl["ranges"])
    dur_diff = abs(info.duration - expected_dur)

    loudness = measure_ebur128(video)
    verify_dir = out_dir or (edl_path.parent / "verify" / "eval")
    verify_dir.mkdir(parents=True, exist_ok=True)

    snapshots: list[str] = []

    # 0. Project-wide EDL overview
    edl_overview = render_edl_timeline(edl_path, verify_dir / "00_edl_overview.png")
    snapshots.append(str(edl_overview))

    # 1. Start & end snapshots
    if info.duration > 0.2:
        p_start = render_timeline(
            video, 0.0, min(info.duration, 2.0), verify_dir / "01_start.png", n_frames=6
        )
        snapshots.append(str(p_start))
        if info.duration > 2.5:
            p_end = render_timeline(
                video,
                max(0.0, info.duration - 2.0),
                info.duration,
                verify_dir / "99_end.png",
                n_frames=6,
            )
            snapshots.append(str(p_end))

    # 2. Cut boundary snapshots (±window_s)
    cursor = 0.0
    for idx, r in enumerate(edl["ranges"][:-1]):
        cursor += float(r["end"]) - float(r["start"])
        s = max(0.0, cursor - window_s)
        e = min(info.duration, cursor + window_s)
        if e - s > 0.1:
            snap = render_timeline(
                video,
                s,
                e,
                verify_dir / f"cut_{idx+1:02d}_at_{cursor:.2f}s.png",
                n_frames=8,
            )
            snapshots.append(str(snap))

    warnings: list[str] = []
    if dur_diff > 0.5:
        warnings.append(
            f"Duration drift {dur_diff:.2f}s (actual={info.duration:.2f}s vs expected={expected_dur:.2f}s)"
        )

    lufs = loudness.get("integrated_lufs")
    peak = loudness.get("true_peak_dbtp")
    if lufs is not None and (lufs < -22.0 or lufs > -10.0):
        warnings.append(f"Integrated loudness {lufs:.1f} LUFS is outside social target (-14 +- 4 LUFS)")
    if peak is not None and peak > -0.5:
        warnings.append(f"True peak {peak:.1f} dBFS exceeds -0.5 dBTP ceiling (clipping risk)")

    report: dict[str, Any] = {
        "video": str(video),
        "edl": str(edl_path),
        "passed": len(warnings) == 0,
        "warnings": warnings,
        "duration": {
            "actual_s": round(info.duration, 3),
            "expected_s": round(expected_dur, 3),
            "diff_s": round(dur_diff, 3),
        },
        "loudness": loudness,
        "resolution": f"{info.displayed_width}x{info.displayed_height}",
        "fps": info.fps,
        "snapshots": snapshots,
    }

    report_path = verify_dir / "eval_report.json"
    if write_html:
        html_path = _render_html_report(report, verify_dir)
        report["html_report"] = str(html_path)

    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
