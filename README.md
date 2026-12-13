# ai-feed

A personal daily digest of AI news. I use it to keep up with AI trends and new tools. It collects posts, has Gemini score them, and sends the best ones to me on Telegram. I built it with Claude Code.

## What it does

Each run (`feed/feed.py`):

1. Fetches candidates from three sources:
   - Reddit, through the Composio Connect MCP endpoint: top posts of the day from r/ClaudeCode, r/ClaudeAI, r/mcp, r/AI_Agents, r/automation, r/ChatGPTCoding and r/LocalLLaMA.
   - Hacker News: the top 60 stories, kept if they have 50+ points and an AI-related keyword in the title.
   - GitHub: releases of `anthropics/claude-code` from the last 36 hours.
2. Looks for "hidden gems": hot Reddit posts with at least 8 comments that did not reach top-of-day. For up to 8 of them it fetches the top comments, because the comments are the point.
3. Sends all candidates in one prompt to Gemini (default model `gemini-2.5-flash`, override with `GEMINI_MODEL`). Gemini returns a 0-10 score, a category and a one-line summary per item.
4. Picks items by bucket, with a minimum score of 7:
   - Claude: up to 6
   - Automation and agents: up to 3
   - General AI: up to 2
   - One hidden gem, minimum score 8

   An unused slot is not given to another bucket.
5. Sends the result to Telegram as HTML messages, split to fit the message size limit. Source errors are appended as a "Feed errors" message.

## State and dedupe

`state/seen.json` holds the ids of items already scored (last 4000) and `last_sent`, the date of the last digest in Manila time. Seen items are skipped on later runs. If a digest was already sent today (Manila date), the run exits unless `--force` is given.

## Schedule

`.github/workflows/daily-feed.yml` runs on cron `17 22 * * *` (UTC), which is 06:17 in Asia/Manila. The workflow runs the unit tests first, then the feed, then commits `state/` back to the repo. It can also be started by hand (`workflow_dispatch`) with a `dry` option (default on: print only, no send, no state save) and a `force` option.

## Secrets

Set as GitHub Actions secrets, or as environment variables locally:

- `COMPOSIO_API_KEY`: Reddit access through Composio
- `GOOGLE_API_KEY`: Gemini
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

Optional: `GITHUB_TOKEN` (authenticates the releases request; the workflow passes the built-in one) and `GEMINI_MODEL`.

## Run locally

Needs Python 3.12 (the version CI uses). The code uses only the standard library. From the repo root:

```
python -m feed.feed --dry     # fetch, score and print; no Telegram, no state saved
python -m feed.feed           # real run
python -m feed.feed --force   # resend even if today's digest went out
```

A dry run still calls Composio and Gemini, so it needs `COMPOSIO_API_KEY` and `GOOGLE_API_KEY`. It ignores the seen list, so it previews everything.

## Tests

```
python -m unittest feed.test_feed
```

The tests cover the Reddit response parsing, slot selection, comment ranking, Telegram message splitting and escaping, and the once-per-day guard.
