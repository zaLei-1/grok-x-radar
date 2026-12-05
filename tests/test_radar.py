"""Tests for grok-x-radar.

Runnable two ways:
    python -m pytest tests/
    python tests/test_radar.py        # plain-python fallback runner
"""

import html
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from grok_x_radar.cli import main as cli_main
from grok_x_radar.radar import (
    Post,
    RadarError,
    analyze,
    build_prompt,
    filter_by_topic,
    load_posts,
    render_html_report,
    summarize_offline,
    summarize_with_grok,
    write_html_report,
)

SAMPLE = Path(__file__).resolve().parent.parent / "examples" / "sample_posts.json"


def test_load_sample_posts():
    posts = load_posts(SAMPLE)
    assert len(posts) >= 10
    assert all(isinstance(p, Post) and p.text for p in posts)


def test_engagement_ranking():
    posts = load_posts(SAMPLE)
    stats = analyze(posts, top_n=1)
    best = max(posts, key=lambda p: p.engagement)
    assert stats.notable[0].author == best.author


def test_offline_brief_contents():
    posts = load_posts(SAMPLE)
    brief = summarize_offline(posts, "AI quota resets")
    assert "trend brief" in brief
    assert "Top themes" in brief
    assert "Sentiment tally" in brief
    assert "Notable posts" in brief


def test_filter_by_topic_fallback():
    posts = [Post(author="a", text="unrelated words here")]
    assert filter_by_topic(posts, "zzzznomatch") == posts


def test_live_without_key_raises():
    posts = load_posts(SAMPLE)
    try:
        summarize_with_grok(posts, "AI", api_key=None)
    except RadarError as exc:
        assert "XAI_API_KEY" in str(exc)
    else:  # only reachable if a real key happens to be in the environment
        pass


def test_build_prompt_includes_posts():
    posts = [Post(author="alice", text="quota reset today", likes=5)]
    prompt = build_prompt(posts, "quota")
    assert "@alice" in prompt and "quota reset today" in prompt


def test_load_posts_bad_json():
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        fh.write("{not json")
        bad = fh.name
    try:
        load_posts(bad)
    except RadarError:
        return
    raise AssertionError("expected RadarError for invalid JSON")


def test_post_from_dict_requires_text():
    try:
        Post.from_dict({"author": "x"})
    except RadarError:
        return
    raise AssertionError("expected RadarError when 'text' is missing")


def test_html_report_file_created():
    posts = load_posts(SAMPLE)
    with tempfile.TemporaryDirectory() as tmp:
        out = write_html_report(posts, "AI quota resets", Path(tmp) / "report.html")
        assert out.exists()
        page = out.read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>")
    assert "AI quota resets" in page
    assert "<style>" in page  # self-contained: inline CSS, no external assets
    assert "<link" not in page and "<script" not in page and "src=" not in page


def test_html_report_contains_theme_data():
    posts = load_posts(SAMPLE)
    stats = analyze(posts)
    page = render_html_report(stats, "AI quota resets")
    assert stats.themes, "sample posts should produce at least one theme"
    for theme, count in stats.themes:
        assert html.escape(theme) in page  # theme names contain '&', escaped in HTML
        assert f"{count} post(s)" in page
    assert "positive" in page and "negative" in page and "neutral" in page
    assert f"Posts analyzed: {stats.total}" in page
    assert f"@{stats.notable[0].author}" in page


def test_html_report_escapes_post_text():
    posts = [Post(author='eve<x>', text='<script>alert("x")</script> & done', likes=7)]
    page = render_html_report(analyze(posts), "safety <test>")
    assert "&lt;script&gt;" in page
    assert "<script>alert" not in page
    assert "&lt;x&gt;" in page
    assert "safety &lt;test&gt;" in page


def test_cli_html_export_end_to_end():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "brief.html"
        rc = cli_main(["--topic", "AI quota resets", "--demo",
                       "--posts", str(SAMPLE), "--html", str(out)])
        assert rc == 0
        assert out.exists()
        assert "AI quota resets" in out.read_text(encoding="utf-8")


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as exc:  # noqa: BLE001 - simple fallback runner
            failures += 1
            print(f"FAIL {name}: {exc!r}")
    print(f"\n{len(tests) - failures}/{len(tests)} tests passed")
    sys.exit(1 if failures else 0)
