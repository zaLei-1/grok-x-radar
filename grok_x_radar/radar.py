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

import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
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
