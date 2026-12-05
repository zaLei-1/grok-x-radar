# grok-x-radar

Turn a pile of posts about a topic into a short, readable **trend brief** —
top themes, notable posts, and an overall sentiment read — using the
[xAI Grok API](https://docs.x.ai), with a fully offline demo mode that
needs no key and no network.

Built for the workflow its author actually lives: tracking AI developer-tool
news on X — quota resets, surprise limit changes, free-trial drops, new model
releases — without doom-scrolling the timeline.

**Live demo:** [zalei-1.github.io/grok-x-radar](https://zalei-1.github.io/grok-x-radar/) —
an HTML report generated from the bundled sample posts with `--demo --html`
(see [docs/index.html](docs/index.html)).

## Why

Important things for developers now get announced (or quietly changed) in
posts: a quota reset here, a pricing change there, an outage in between.
`grok-x-radar` takes a JSON collection of posts on a topic and compresses
them into a one-screen brief you can read in 30 seconds.

## Quickstart

No dependencies — Python 3.9+ standard library only (`urllib` is used for
the API call, so it runs anywhere Python runs).

```bash
git clone https://github.com/zaLei-1/grok-x-radar.git
cd grok-x-radar

# Offline demo, bundled sample posts, zero setup:
python -m grok_x_radar --topic "AI quota resets" --demo
```

## Demo mode

`--demo` runs completely offline:

- posts come from `examples/sample_posts.json` (or any file passed with
  `--posts`),
- the brief is produced by a built-in **rule-based summarizer**: keyword
  theme tagging (quota/pricing/releases/outages/tips), a rough
  positive/negative/neutral keyword tally, and notable posts ranked by a
  weighted engagement score (`likes + 2×reposts + replies`).

Real output from the bundled sample (12 posts, 7 matched the topic filter):

```
# Grok X Radar — trend brief
Topic: AI quota resets
Posts analyzed: 7 (offline rule-based summary)

## Top themes
- Quota resets & limits: 5 post(s)
- Free offers & pricing: 2 post(s)
- Tips & workflows: 2 post(s)
- New models & releases: 1 post(s)
- Outages & bugs: 1 post(s)

## Sentiment tally (rough, keyword-based)
- positive: 3  negative: 1  neutral: 3

## Notable posts (by engagement)
- @promptcraft (likes 923, reposts 210, replies 76): How to get more out of a limited quota: ...
- @quota_watch (likes 842, reposts 96, replies 121): Codex quota just reset again, second time this week. ...
- @studentbuilds (likes 689, reposts 154, replies 45): Free trial alert: students can claim a month of the premium AI bundle this week. ...
```

## Live mode (Grok API)

With an xAI API key, `--live` sends the posts to Grok and returns a
model-written brief (top themes, notable posts, overall sentiment):

```bash
export XAI_API_KEY="xai-..."
python -m grok_x_radar --topic "Grok" --live
python -m grok_x_radar --topic "Grok" --live --model grok-4   # default model
```

It calls `POST https://api.x.ai/v1/chat/completions` (OpenAI-compatible
shape) with the posts rendered into the prompt. Without a key it exits
with a clear error pointing you at demo mode — no stack traces.

### Getting an xAI API key

1. Sign in at [console.x.ai](https://console.x.ai).
2. Create an API key under **API Keys**.
3. Export it as `XAI_API_KEY` (never commit it — `.env` is git-ignored here).

## Usage

```
python -m grok_x_radar [-h] [--topic TOPIC] [--posts POSTS]
                       [--demo | --live] [--model MODEL] [--top N]
                       [--html PATH]
```

- `--topic` — what to brief on; also used to filter the posts file
  (falls back to all posts if nothing matches).
- `--posts` — path to a JSON list of posts
  (`author`, `text`, `likes`, `reposts`, `replies`, `url`).
- `--demo` / `--live` — offline rule-based brief vs. Grok-generated brief.
  With neither flag, demo mode is used.
- `--model` — Grok model for live mode (default `grok-4`, or `$XAI_MODEL`).
- `--top` — number of notable posts to list in demo mode (default 3).
- `--html PATH` — also write a self-contained HTML report of the brief
  (inline CSS, no external assets) to `PATH`: topic, generation time,
  key themes with counts, sentiment summary and top posts. Works in both
  modes; in `--live` mode the Grok brief text is included as well.
  Example: `python -m grok_x_radar --topic "AI quota resets" --demo --html report.html`

Bring your own posts: any JSON list in the sample format works, e.g.
exports from an X search, a bookmarked-posts dump, or your own scraper.

## Tests

```bash
python tests/test_radar.py     # no pytest needed
python -m pytest tests/        # also pytest-compatible
```

## Project layout

```
grok_x_radar/
    radar.py    # post loading, topic filter, offline summarizer, HTML report, Grok API client
    cli.py      # argparse entry point
    __main__.py # python -m grok_x_radar
examples/sample_posts.json
docs/index.html # demo HTML report (the live-demo page above)
tests/test_radar.py
```

## Roadmap

- Live X search backend (fetch posts by topic instead of reading a file)
- Scheduled briefs: cron-friendly `--since` window + Markdown file output
- Multi-topic watchlist config for the tools/accounts you follow
- ~~Optional HTML brief rendering for sharing~~ — done, see `--html`

## License

MIT — see [LICENSE](LICENSE).
