"""Unified CLI for video-forge (`video-forge` / `vf`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from video_forge import __version__
from video_forge.asr import PROVIDER_NAMES
from video_forge.evaluate import evaluate_render
from video_forge.grade import PRESETS, apply_grade, auto_grade_for_clip, get_preset
from video_forge.pack import pack_transcripts
from video_forge.platform_utils import check_environment, parse_fps, probe_video
from video_forge.render import render_edl
from video_forge.timeline import render_edl_timeline, render_timeline
from video_forge.transcribe import transcribe_batch, transcribe_one
from video_forge.workflow import init_project, scan_transcripts


def _parse_fps_arg(val: str) -> str:
    try:
        return parse_fps(val)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="video-forge",
        description="Cross-platform, multi-language, pluggable-ASR agentic video editing toolkit",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    # doctor
    sub.add_parser("doctor", help="Check FFmpeg, fonts, Python, and ASR backend readiness")

    # init
    p_init = sub.add_parser("init", help="Inventory a footage folder and scaffold edit/project.md")
    p_init.add_argument("videos_dir", type=Path, help="Directory containing raw video files")
    p_init.add_argument("--edit-dir", type=Path, default=None, help="Custom edit output directory")

    # scan
    p_scan = sub.add_parser("scan", help="Pre-scan transcripts for EN/CJK fillers and long silences")
    p_scan.add_argument("edit_dir", type=Path, help="Edit directory containing transcripts/")
    p_scan.add_argument("--silence-min", type=float, default=1.0, help="Long silence threshold in seconds")

    # probe
    p_probe = sub.add_parser("probe", help="Inspect video metadata via ffprobe")
    p_probe.add_argument("videos", nargs="+", type=Path, help="One or more video files")

    # transcribe
    p_tr = sub.add_parser("transcribe", help="Transcribe a single video or a directory of videos")
    p_tr.add_argument("target", type=Path, help="Video file or directory containing videos")
    p_tr.add_argument("--edit-dir", type=Path, default=None, help="Output edit dir (default: <target>/edit)")
    p_tr.add_argument("--provider", choices=PROVIDER_NAMES, default=None, help="ASR backend")
    p_tr.add_argument("--model", type=str, default=None, help="Override ASR model name/size")
    p_tr.add_argument("--base-url", type=str, default=None, help="Override OpenAI-compatible base URL")
    p_tr.add_argument("--srt", type=Path, default=None, help="Explicit .srt/.vtt file for --provider srt")
    p_tr.add_argument("--language", type=str, default=None, help="ISO language code (e.g. zh, en)")
    p_tr.add_argument("--num-speakers", type=int, default=None, help="Optional speaker count hint")
    p_tr.add_argument("--audio-track", type=int, default=0, help="Zero-based audio track index")
    p_tr.add_argument("--workers", type=int, default=4, help="Parallel workers for batch cloud ASR")
    p_tr.add_argument("--force", action="store_true", help="Ignore cached transcripts and re-transcribe")

    # pack
    p_pk = sub.add_parser("pack", help="Pack transcripts/*.json into takes_packed.md")
    p_pk.add_argument("edit_dir", type=Path, help="Edit directory containing transcripts/")
    p_pk.add_argument("--silence-threshold", type=float, default=0.5, help="Phrase break silence (s)")
    p_pk.add_argument("-o", "--output", type=Path, default=None, help="Custom output markdown path")

    # timeline
    p_tl = sub.add_parser("timeline", help="Render filmstrip+waveform PNG or full EDL overview PNG")
    p_tl.add_argument("video", type=Path, nargs="?", help="Source video (range mode)")
    p_tl.add_argument("start", type=float, nargs="?", help="Start time in seconds (range mode)")
    p_tl.add_argument("end", type=float, nargs="?", help="End time in seconds (range mode)")
    p_tl.add_argument("--edl", type=Path, default=None, help="Render full-project overview from edl.json")
    p_tl.add_argument("-o", "--output", type=Path, default=None, help="Output PNG path")
    p_tl.add_argument("--n-frames", type=int, default=10, help="Frames in filmstrip (default: 10)")
    p_tl.add_argument("--transcript", type=Path, default=None, help="Optional transcript JSON path")

    # grade
    p_gr = sub.add_parser("grade", help="Analyze or apply FFmpeg color grade")
    p_gr.add_argument("input", type=Path, nargs="?", help="Input video")
    p_gr.add_argument("-o", "--output", type=Path, default=None, help="Output video")
    p_gr.add_argument("--preset", choices=sorted(PRESETS.keys()), default=None, help="Named preset")
    p_gr.add_argument("--filter", type=str, default=None, help="Raw FFmpeg filter string")
    p_gr.add_argument("--analyze", type=Path, default=None, help="Analyze video and print auto-grade")
    p_gr.add_argument("--print-preset", type=str, default=None, help="Print preset filter and exit")
    p_gr.add_argument("--list-presets", action="store_true", help="List presets and exit")

    # render
    p_rd = sub.add_parser("render", help="Render video from edl.json")
    p_rd.add_argument("edl", type=Path, help="Path to edl.json")
    p_rd.add_argument("-o", "--output", type=Path, required=True, help="Output MP4 path")
    p_rd.add_argument("--preview", action="store_true", help="1080p medium CRF 22 QC preview")
    p_rd.add_argument("--draft", action="store_true", help="720p ultrafast CRF 28 fast draft")
    p_rd.add_argument("--build-subtitles", action="store_true", help="Generate master.srt from transcripts")
    p_rd.add_argument("--no-subtitles", action="store_true", help="Disable subtitle burning")
    p_rd.add_argument(
        "--subtitle-style",
        choices=("auto", "bold-overlay", "cjk-clean", "natural-sentence"),
        default="auto",
        help="Subtitle chunking/styling preset (default: auto)",
    )
    p_rd.add_argument("--font-name", type=str, default=None, help="Override subtitle font family")
    p_rd.add_argument("--font-size", type=int, default=None, help="Override subtitle font size")
    p_rd.add_argument("--margin-v", type=int, default=None, help="Override subtitle vertical margin")
    p_rd.add_argument("--no-loudnorm", action="store_true", help="Skip -14 LUFS loudness normalization")
    p_rd.add_argument("--fps", type=_parse_fps_arg, default=None, help="Force output FPS (e.g. 30, 30000/1001)")
    p_rd.add_argument(
        "--resolution",
        type=str,
        default=None,
        help="Force output canvas WxH (e.g. 1920x1080, 1080x1920, 1080x1080). Auto-pads mixed aspect sources.",
    )

    # eval
    p_ev = sub.add_parser("eval", help="Run automated Self-Eval (cut snapshots + ebur128 + HTML report)")
    p_ev.add_argument("video", type=Path, help="Rendered video file")
    p_ev.add_argument("--edl", type=Path, required=True, help="EDL JSON used to render the video")
    p_ev.add_argument("-o", "--out-dir", type=Path, default=None, help="Directory for eval snapshots/report")
    p_ev.add_argument("--window", type=float, default=1.5, help="Half-window around cuts in seconds")
    p_ev.add_argument("--no-html", action="store_true", help="Skip generating eval_report.html")

    return ap


def main(argv: list[str] | None = None) -> None:
    ap = build_parser()
    args = ap.parse_args(argv)

    try:
        if args.command == "doctor":
            print(json.dumps(check_environment(), indent=2, ensure_ascii=False))
            return

        if args.command == "init":
            inv = init_project(args.videos_dir, edit_dir=args.edit_dir)
            print(json.dumps(inv, indent=2, ensure_ascii=False))
            return

        if args.command == "scan":
            rep = scan_transcripts(args.edit_dir, silence_min_s=args.silence_min)
            print(json.dumps(rep, indent=2, ensure_ascii=False))
            return

        if args.command == "probe":
            results = [probe_video(v).to_dict() for v in args.videos]
            print(json.dumps(results if len(results) > 1 else results[0], indent=2, ensure_ascii=False))
            return

        if args.command == "transcribe":
            target = args.target.resolve()
            if target.is_dir():
                edit_dir = (args.edit_dir or (target / "edit")).resolve()
                transcribe_batch(
                    target,
                    edit_dir,
                    provider_name=args.provider,
                    model=args.model,
                    base_url=args.base_url,
                    language=args.language,
                    num_speakers=args.num_speakers,
                    audio_track=args.audio_track,
                    workers=args.workers,
                    force=args.force,
                )
            else:
                edit_dir = (args.edit_dir or (target.parent / "edit")).resolve()
                transcribe_one(
                    target,
                    edit_dir,
                    provider_name=args.provider,
                    model=args.model,
                    base_url=args.base_url,
                    srt_path=args.srt,
                    language=args.language,
                    num_speakers=args.num_speakers,
                    audio_track=args.audio_track,
                    force=args.force,
                )
            return

        if args.command == "pack":
            pack_transcripts(
                args.edit_dir.resolve(),
                silence_threshold=args.silence_threshold,
                output_path=args.output,
            )
            return

        if args.command == "timeline":
            if args.edl:
                out = args.output or (args.edl.resolve().parent / "verify" / "edl_overview.png")
                saved = render_edl_timeline(args.edl.resolve(), out)
                print(f"saved: {saved}")
                return
            if not args.video or args.start is None or args.end is None:
                ap.error("timeline requires either --edl <edl.json> or <video> <start> <end>")
            video = args.video.resolve()
            out = args.output or (video.parent / "edit" / "verify" / f"{video.stem}_{args.start:.2f}-{args.end:.2f}.png")
            saved = render_timeline(
                video,
                args.start,
                args.end,
                out,
                n_frames=args.n_frames,
                transcript=args.transcript,
            )
            print(f"saved: {saved}")
            return

        if args.command == "grade":
            if args.list_presets:
                for name, flt in PRESETS.items():
                    print(f"{name}: {flt or '(no filter)'}")
                return
            if args.print_preset:
                print(get_preset(args.print_preset))
                return
            if args.analyze:
                flt, stats = auto_grade_for_clip(args.analyze.resolve(), verbose=True)
                print(json.dumps({"filter": flt, "stats": stats}, indent=2))
                return
            if not args.input or not args.output:
                ap.error("grade requires <input> -o <output>, or --analyze/--list-presets/--print-preset")
            if args.filter is not None:
                flt = args.filter
            elif args.preset is not None:
                flt = get_preset(args.preset)
            else:
                flt, _ = auto_grade_for_clip(args.input.resolve(), verbose=True)
            apply_grade(args.input.resolve(), args.output.resolve(), flt)
            print(f"done: {args.output}")
            return

        if args.command == "render":
            render_edl(
                args.edl,
                args.output,
                preview=args.preview,
                draft=args.draft,
                build_subtitles=args.build_subtitles,
                no_subtitles=args.no_subtitles,
                subtitle_style=args.subtitle_style,
                font_name=args.font_name,
                font_size=args.font_size,
                margin_v=args.margin_v,
                no_loudnorm=args.no_loudnorm,
                fps=args.fps,
                resolution=args.resolution,
            )
            return

        if args.command == "eval":
            report = evaluate_render(
                args.video,
                args.edl,
                out_dir=args.out_dir,
                window_s=args.window,
                write_html=not args.no_html,
            )
            print(json.dumps(report, indent=2, ensure_ascii=False))
            if not report["passed"]:
                sys.exit(2)
            return

    except Exception as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
