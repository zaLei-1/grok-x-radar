"""Command-line interface for grok-x-radar.

Examples:
    python -m grok_x_radar --topic "AI quota resets" --demo
    python -m grok_x_radar --topic "AI quota resets" --demo --html report.html
    XAI_API_KEY=xai-... python -m grok_x_radar --topic "Grok" --live
"""

from __future__ import annotations

import argparse
import os
import sys

from .radar import (
    DEFAULT_MODEL,
    DEFAULT_POSTS,
    RadarError,
    filter_by_topic,
    load_posts,
    summarize_offline,
    summarize_with_grok,
    write_html_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grok-x-radar",
        description="Collect posts about a topic and produce a short trend brief.",
    )
    parser.add_argument("--topic", default="AI quota resets",
                        help='Topic to brief on (default: "AI quota resets").')
    parser.add_argument("--posts", default=str(DEFAULT_POSTS),
                        help="Path to a JSON file of posts (default: bundled sample posts).")
    parser.add_argument("--demo", action="store_true",
                        help="Offline mode: rule-based summary, no network, no API key.")
    parser.add_argument("--live", action="store_true",
                        help="Live mode: generate the brief with the xAI Grok API "
                             "(requires the XAI_API_KEY environment variable).")
    parser.add_argument("--model", default=os.environ.get("XAI_MODEL", DEFAULT_MODEL),
                        help=f"Grok model for --live mode (default: {DEFAULT_MODEL}).")
    parser.add_argument("--top", type=int, default=3,
                        help="How many notable posts to list in demo mode (default: 3).")
    parser.add_argument("--html", metavar="PATH", default=None,
                        help="Also write a self-contained HTML report of the brief to PATH.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.demo and args.live:
        print("error: --demo and --live are mutually exclusive.", file=sys.stderr)
        return 2
    try:
        posts = filter_by_topic(load_posts(args.posts), args.topic)
        brief_text = None
        if args.live:
            brief_text = summarize_with_grok(posts, args.topic, model=args.model)
            print(brief_text)
        else:
            if not args.demo:
                print("(demo mode — pass --live with XAI_API_KEY set for a Grok-generated brief)\n")
            print(summarize_offline(posts, args.topic, top_n=args.top))
        if args.html:
            out = write_html_report(
                posts, args.topic, args.html, top_n=args.top,
                brief_text=brief_text,
            )
            print(f"\nHTML report written to {out}")
    except RadarError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
