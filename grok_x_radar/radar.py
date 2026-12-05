"""Core logic for grok-x-radar.

Collects posts about a topic (from a JSON file today; a live X search
backend is on the roadmap) and turns them into a short trend brief.

Two brief generators are provided:

* :func:`summarize_offline` — a deterministic, rule-based summarizer that
  needs no network and no API key. This powers ``--demo`` mode.
* :func:`summarize_with_grok` — sends the posts to the xAI Grok API
  (``https://api.x.ai/v1/chat/completions``) and returns the model's brief.

Only the Python standard library is used, so the tool runs anywhere
Python 3.9+ runs.
"""

from __future__ import annotations

import html
import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

XAI_API_URL = "https://api.x.ai/v1/chat/completions"
DEFAULT_MODEL = "grok-4"
DEFAULT_POSTS = Path(__file__).resolve().parent.parent / "examples" / "sample_posts.json"


class RadarError(Exception):
    """Raised for user-facing errors (bad input, missing key, API failure)."""


@dataclass
class Post:
    """One social post, normalized from the input JSON."""

    author: str
    text: str
    likes: int = 0
    reposts: int = 0
    replies: int = 0
    url: str = ""

    @property
    def engagement(self) -> int:
        """Weighted engagement score used to rank notable posts."""
        return self.likes + 2 * self.reposts + self.replies

    @classmethod
    def from_dict(cls, raw: dict) -> "Post":
        if not isinstance(raw, dict) or "text" not in raw:
            raise RadarError(f"Each post must be an object with a 'text' field, got: {raw!r}")
        return cls(
            author=str(raw.get("author", "unknown")),
            text=str(raw["text"]),
            likes=int(raw.get("likes", 0)),
            reposts=int(raw.get("reposts", 0)),
            replies=int(raw.get("replies", 0)),
            url=str(raw.get("url", "")),
        )


def load_posts(path: str | Path) -> list[Post]:
    """Load and validate posts from a JSON file (a list of post objects)."""
    path = Path(path)
    if not path.exists():
        raise RadarError(f"Posts file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RadarError(f"Posts file is not valid JSON ({path}): {exc}") from exc
    if not isinstance(data, list) or not data:
        raise RadarError(f"Posts file must contain a non-empty JSON list: {path}")
    return [Post.from_dict(item) for item in data]


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def filter_by_topic(posts: list[Post], topic: str) -> list[Post]:
    """Keep posts that mention at least one meaningful topic token.

    Falls back to all posts when nothing matches, so a brief is always
    produced and the caller can note that the topic filter matched zero.
    """
    stop = {"a", "an", "the", "of", "for", "and", "or", "in", "on", "to"}
    keywords = [t for t in _tokens(topic) if t not in stop and len(t) > 1]
    if not keywords:
        return list(posts)
    matched = [p for p in posts if any(k in p.text.lower() for k in keywords)]
    return matched if matched else list(posts)


# --- Offline rule-based summarizer -------------------------------------------

THEMES: dict[str, tuple[str, ...]] = {
    "Quota resets & limits": ("quota", "reset", "limit", "rate limit", "usage", "credits"),
    "Free offers & pricing": ("free", "trial", "discount", "deal", "price", "cheap", "$"),
    "New models & releases": ("launch", "released", "new model", "announce", "update", "v2", "beta"),
    "Outages & bugs": ("down", "outage", "bug", "broken", "error", "slow"),
    "Tips & workflows": ("tip", "how to", "workflow", "prompt", "trick", "guide"),
}

POSITIVE_WORDS = {
    "great", "love", "amazing", "free", "finally", "huge", "best", "fast",
    "excited", "awesome", "win", "good", "nice", "incredible",
}
NEGATIVE_WORDS = {
    "down", "bug", "broken", "slow", "bad", "worst", "hate", "frustrating",
    "expensive", "outage", "error", "annoying", "scam",
}


@dataclass
class BriefStats:
    total: int
    themes: list[tuple[str, int]] = field(default_factory=list)
    sentiment: Counter = field(default_factory=Counter)
    notable: list[Post] = field(default_factory=list)


def analyze(posts: list[Post], top_n: int = 3) -> BriefStats:
    """Compute theme counts, a rough sentiment tally and notable posts."""
    theme_counts: Counter = Counter()
    sentiment: Counter = Counter()
    for post in posts:
        text = post.text.lower()
        for theme, words in THEMES.items():
            if any(w in text for w in words):
                theme_counts[theme] += 1
        words = set(_tokens(post.text))
        pos, neg = len(words & POSITIVE_WORDS), len(words & NEGATIVE_WORDS)
        sentiment["positive" if pos > neg else "negative" if neg > pos else "neutral"] += 1
    notable = sorted(posts, key=lambda p: p.engagement, reverse=True)[:top_n]
    return BriefStats(
        total=len(posts),
        themes=theme_counts.most_common(),
        sentiment=sentiment,
        notable=notable,
    )


def summarize_offline(posts: list[Post], topic: str, top_n: int = 3) -> str:
    """Build a readable trend brief without any network access."""
    stats = analyze(posts, top_n=top_n)
    lines = [
        f"# Grok X Radar — trend brief",
        f"Topic: {topic}",
        f"Posts analyzed: {stats.total} (offline rule-based summary)",
        "",
        "## Top themes",
    ]
    if stats.themes:
        lines += [f"- {theme}: {count} post(s)" for theme, count in stats.themes]
    else:
        lines.append("- No dominant theme detected in this sample.")
    lines += [
        "",
        "## Sentiment tally (rough, keyword-based)",
        f"- positive: {stats.sentiment.get('positive', 0)}  "
        f"negative: {stats.sentiment.get('negative', 0)}  "
        f"neutral: {stats.sentiment.get('neutral', 0)}",
        "",
        "## Notable posts (by engagement)",
    ]
    for post in stats.notable:
        lines.append(
            f"- @{post.author} (likes {post.likes}, reposts {post.reposts}, "
            f"replies {post.replies}): {post.text}"
        )
    return "\n".join(lines)


# --- HTML report export --------------------------------------------------------

_HTML_CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
       background: linear-gradient(160deg, #0d0221 0%, #1a0533 55%, #2b0a4a 100%);
       color: #f2eefc; min-height: 100vh; }
main { max-width: 880px; margin: 0 auto; padding: 40px 20px 56px; }
header { border-bottom: 2px solid #e94584; padding-bottom: 16px; margin-bottom: 28px; }
h1 { margin: 0 0 6px; font-size: 1.9rem; letter-spacing: .5px; }
h1 .accent { color: #05d9e8; }
.topic { font-size: 1.15rem; color: #ffd319; margin: 4px 0; }
.meta { color: #b8aed6; font-size: .9rem; }
section { background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.09);
          border-radius: 12px; padding: 20px 22px; margin-bottom: 22px; }
h2 { margin: 0 0 14px; font-size: 1.15rem; color: #05d9e8; text-transform: uppercase;
     letter-spacing: 1px; }
.theme { margin-bottom: 12px; }
.theme:last-child { margin-bottom: 0; }
.theme-head { display: flex; justify-content: space-between; font-size: .95rem; margin-bottom: 5px; }
.theme-count { color: #b8aed6; }
.bar-track { background: rgba(255,255,255,.09); border-radius: 6px; height: 10px; overflow: hidden; }
.bar { background: linear-gradient(90deg, #e94584, #ff2975); height: 100%; border-radius: 6px; }
.chips { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.chip { flex: 1 1 120px; text-align: center; border-radius: 10px; padding: 12px 8px;
        background: rgba(255,255,255,.06); }
.chip .num { display: block; font-size: 1.5rem; font-weight: 700; }
.chip .lbl { font-size: .8rem; color: #b8aed6; text-transform: uppercase; letter-spacing: 1px; }
.chip.pos .num { color: #4ade80; } .chip.neg .num { color: #f87171; } .chip.neu .num { color: #e2e8f0; }
.summary { color: #e7e2f7; margin: 0; }
.post { border-top: 1px solid rgba(255,255,255,.09); padding: 14px 0; }
.post:first-of-type { border-top: none; padding-top: 2px; }
.post-head { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px;
             font-size: .88rem; color: #b8aed6; margin-bottom: 6px; }
.author { color: #ffd319; font-weight: 600; }
.post p { margin: 0; line-height: 1.55; }
.post a { color: #05d9e8; font-size: .85rem; }
.brief { white-space: normal; line-height: 1.6; }
footer { color: #8f86ad; font-size: .82rem; text-align: center; margin-top: 8px; }
.empty { color: #b8aed6; }
"""


def render_html_report(
    stats: BriefStats,
    topic: str,
    generated_at: datetime | None = None,
    brief_text: str | None = None,
) -> str:
    """Render a :class:`BriefStats` as a self-contained HTML report.

    All dynamic content is HTML-escaped; the CSS is inlined and there are
    no external assets, so the file can be shared or hosted as-is (e.g.
    on GitHub Pages).
    """
    esc = html.escape
    generated_at = generated_at or datetime.now().astimezone()
    stamp = generated_at.strftime("%Y-%m-%d %H:%M %Z")

    max_theme = max((count for _, count in stats.themes), default=0) or 1
    if stats.themes:
        theme_rows = "\n".join(
            '<div class="theme"><div class="theme-head">'
            f"<span>{esc(theme)}</span>"
            f'<span class="theme-count">{count} post(s)</span></div>'
            f'<div class="bar-track"><div class="bar" style="width:{count * 100 // max_theme}%"></div></div></div>'
            for theme, count in stats.themes
        )
    else:
        theme_rows = '<p class="empty">No dominant theme detected in this sample.</p>'

    pos = stats.sentiment.get("positive", 0)
    neg = stats.sentiment.get("negative", 0)
    neu = stats.sentiment.get("neutral", 0)
    dominant = max(
        (("positive", pos), ("negative", neg), ("neutral", neu)),
        key=lambda item: item[1],
    )[0]
    sentiment_summary = (
        f"Overall read: mostly {dominant} — {pos} positive, {neg} negative and "
        f"{neu} neutral out of {stats.total} post(s) (rough, keyword-based)."
    )

    if stats.notable:
        post_cards = []
        for post in stats.notable:
            link = (
                f' <a href="{esc(post.url, quote=True)}">view post</a>' if post.url else ""
            )
            post_cards.append(
                '<div class="post"><div class="post-head">'
                f'<span class="author">@{esc(post.author)}</span>'
                f"<span>likes {post.likes} · reposts {post.reposts} · replies {post.replies}</span>"
                f"</div><p>{esc(post.text)}{link}</p></div>"
            )
        posts_html = "\n".join(post_cards)
    else:
        posts_html = '<p class="empty">No posts to show.</p>'

    brief_section = ""
    if brief_text:
        brief_html = esc(brief_text).replace("\n", "<br>\n")
        brief_section = (
            f'<section><h2>Grok brief</h2><div class="brief">{brief_html}</div></section>\n'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Grok X Radar — {esc(topic)}</title>
<style>{_HTML_CSS}</style>
</head>
<body>
<main>
<header>
<h1>Grok <span class="accent">X Radar</span> — trend brief</h1>
<p class="topic">Topic: {esc(topic)}</p>
<p class="meta">Generated {esc(stamp)} · Posts analyzed: {stats.total} · Offline rule-based summary</p>
</header>
<section>
<h2>Key themes</h2>
{theme_rows}
</section>
<section>
<h2>Sentiment</h2>
<div class="chips">
<div class="chip pos"><span class="num">{pos}</span><span class="lbl">positive</span></div>
<div class="chip neg"><span class="num">{neg}</span><span class="lbl">negative</span></div>
<div class="chip neu"><span class="num">{neu}</span><span class="lbl">neutral</span></div>
</div>
<p class="summary">{esc(sentiment_summary)}</p>
</section>
<section>
<h2>Top posts (by engagement)</h2>
{posts_html}
</section>
{brief_section}<footer>Generated by grok-x-radar · https://github.com/zaLei-1/grok-x-radar</footer>
</main>
</body>
</html>
"""


def write_html_report(
    posts: list[Post],
    topic: str,
    path: str | Path,
    top_n: int = 3,
    brief_text: str | None = None,
    generated_at: datetime | None = None,
) -> Path:
    """Analyze ``posts`` and write the HTML report to ``path``.

    Parent directories are created as needed. Returns the written path.
    """
    stats = analyze(posts, top_n=top_n)
    out = Path(path)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        render_html_report(stats, topic, generated_at=generated_at, brief_text=brief_text),
        encoding="utf-8",
    )
    return out


# --- Live Grok API summarizer -------------------------------------------------

def build_prompt(posts: list[Post], topic: str) -> str:
    """Render the posts into the user prompt sent to the Grok API."""
    rendered = "\n".join(
        f"- @{p.author} (likes {p.likes}, reposts {p.reposts}): {p.text}" for p in posts
    )
    return (
        f"You are a trend analyst. Below are recent posts about \"{topic}\".\n"
        "Write a short trend brief with three sections: Top themes, "
        "Notable posts (name the authors), and Overall sentiment. "
        "Be concrete, do not invent posts or facts that are not below.\n\n"
        f"Posts:\n{rendered}"
    )


def summarize_with_grok(
    posts: list[Post],
    topic: str,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    timeout: int = 60,
) -> str:
    """Generate a brief with the xAI Grok chat completions API.

    Uses the OpenAI-compatible endpoint shape documented by xAI:
    ``POST https://api.x.ai/v1/chat/completions`` with a Bearer key and a
    ``messages`` array; the reply text is ``choices[0].message.content``.
    """
    api_key = api_key or os.environ.get("XAI_API_KEY")
    if not api_key:
        raise RadarError(
            "No xAI API key found. Set the XAI_API_KEY environment variable "
            "(get one at https://console.x.ai) or run with --demo for the "
            "offline summarizer."
        )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a concise trend analyst."},
            {"role": "user", "content": build_prompt(posts, topic)},
        ],
        "temperature": 0.3,
    }
    request = urllib.request.Request(
        XAI_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RadarError(f"xAI API returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RadarError(f"Could not reach the xAI API: {exc.reason}") from exc
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RadarError(f"Unexpected xAI API response shape: {data!r}") from exc
