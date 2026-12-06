"""Daily AI feed: Reddit (via Composio Connect MCP) + HN + claude-code releases -> Gemini -> Telegram."""
import html, json, os, re, sys, time, traceback, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = os.path.join(os.path.dirname(__file__), "..", "state", "seen.json")

# sub -> (bucket, pages of 8 top-of-day posts). Quiet subs need only one page.
SUBS = {
    "ClaudeCode": ("claude", 3), "ClaudeAI": ("claude", 3),
    "mcp": ("auto", 1), "AI_Agents": ("auto", 1), "automation": ("auto", 1), "ChatGPTCoding": ("auto", 1),
    "LocalLLaMA": ("general", 2),
}
SLOTS = {"claude": 6, "auto": 3, "general": 2}  # plus 1 hidden-gem slot; unused slots are not lent to other buckets
LABELS = {"claude": "Claude", "auto": "Automation and agents", "general": "General AI", "gem": "Hidden gem (the comments are the value)"}
THRESHOLD = 7
GEM_THRESHOLD = 8
GEM_MIN_COMMENTS = 8   # guess: a post needs this many comments to be worth a comment fetch
GEM_MAX_FETCH = 8      # comment fetches per day (1 Composio call each)
HN_KEYWORDS = re.compile(r"\b(claude|anthropic|llm|gpt|openai|gemini|agent|mcp|codex|cursor|copilot|ai)\b", re.I)
MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
CATEGORIES = ["tip", "recommendation", "trend", "ai-advance", "new-feature", "must-do", "repo"]


def http(url, data=None, headers=None, method=None, timeout=60):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


# ---- Composio Connect MCP (stateless JSON-RPC) ----
def mcp_call(args):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "COMPOSIO_MULTI_EXECUTE_TOOL", "arguments": args}}
    txt = http("https://connect.composio.dev/mcp", json.dumps(body).encode(), {
        "x-consumer-api-key": os.environ["COMPOSIO_API_KEY"], "content-type": "application/json",
        "accept": "application/json, text/event-stream"})
    for line in txt.splitlines():
        if line.startswith("data:"):
            txt = line[5:]
            break
    return json.loads(json.loads(txt)["result"]["content"][0]["text"])


def reddit_tool(slug, arguments):
    out = mcp_call({"tools": [{"tool_slug": slug, "arguments": arguments}], "sync_response_to_workbench": False,
                    "thought": "daily feed", "current_step": "fetch"})
    res = out["data"]["results"][0]
    if res.get("error"):
        raise RuntimeError(f"{slug}: {res['error']}")
    return res["response"]


def find_children(o):
    """Reddit listings nest 'children' at varying depth; find the first list of {data: ...} dicts."""
    if isinstance(o, dict):
        c = o.get("children")
        if isinstance(c, list) and all(isinstance(x, dict) and "data" in x for x in c):
            return c
        for v in o.values():
            r = find_children(v)
            if r is not None:
                return r
    return None


def find_after(o):
    if isinstance(o, dict):
        if isinstance(o.get("after"), str):
            return o["after"]
        for v in o.values():
            r = find_after(v)
            if r:
                return r
    return None


def norm_reddit(child):
    d = child.get("data", {})
    if not d.get("id"):
        return None
    sub = d.get("subreddit", "?")
    return {"id": "r_" + d["id"], "src": "r/" + sub, "bucket": SUBS.get(sub, ("general", 0))[0], "title": d.get("title") or "(comment)",
            "url": "https://www.reddit.com" + d.get("permalink", ""), "score": d.get("score", 0), "comments": d.get("num_comments", 0),
            "text": (d.get("selftext") or "")[:2500], "stickied": bool(d.get("stickied")), "gem": False}


def fetch_reddit(per_page=8):
    """Composio inlines only small responses (large ones come back as a truncated 'data_preview'), so page in small chunks."""
    items = []
    for sub, (_, pages) in SUBS.items():
        after = None
        for _ in range(pages):
            args = {"subreddit": sub, "t": "day", "limit": per_page, **({"after": after} if after else {})}
            resp = reddit_tool("REDDIT_GET_R_TOP", args)
            ch = find_children(resp)
            if ch is None:
                raise RuntimeError(f"{sub}: response not inline (keys={list(resp)}); lower per_page")
            items += [x for x in map(norm_reddit, ch) if x]
            after = find_after(resp)
            if not after or not ch:
                break
    return items


def comment_lines(resp, n=3):
    """Top n comments as '[score] body' strings; skips 'more' stubs."""
    ch = find_children(resp) or []
    cs = [c["data"] for c in ch if c.get("kind") == "t1" and c["data"].get("body")]
    cs.sort(key=lambda c: -c.get("score", 0))
    return [f"[{c.get('score', 0)}] {c['body'][:350]}" for c in cs[:n]], (cs[0].get("score", 0) if cs else 0)


def fetch_gems(exclude_ids):
    """Hot posts that did not make top-of-day but have a discussion. Comments are fetched only for the busiest few."""
    cands = []
    for sub in SUBS:
        resp = reddit_tool("REDDIT_RETRIEVE_REDDIT_POST", {"subreddit": sub, "sort": "hot", "limit": 10})
        for x in map(norm_reddit, find_children(resp) or []):
            if x and x["id"] not in exclude_ids and not x["stickied"] and x["comments"] >= GEM_MIN_COMMENTS:
                cands.append(x)
    cands.sort(key=lambda x: -x["comments"])
    gems = []
    for x in cands[:GEM_MAX_FETCH]:
        try:
            lines, top = comment_lines(reddit_tool("REDDIT_RETRIEVE_POST_COMMENTS", {
                "article": x["id"][2:], "subreddit": x["src"][2:], "limit": 8, "sort": "top"}))
        except Exception:
            traceback.print_exc()
            continue
        if lines:
            gems.append({**x, "gem": True, "bucket": "gem", "text": (x["text"][:400] + "\nTOP COMMENTS:\n" + "\n".join(lines))[:2200], "top_comment": top})
    return gems


# ---- Hacker News ----
def fetch_hn():
    ids = json.loads(http("https://hacker-news.firebaseio.com/v0/topstories.json"))[:60]
    out = []
    for i in ids:
        d = json.loads(http(f"https://hacker-news.firebaseio.com/v0/item/{i}.json"))
        if d and d.get("type") == "story" and d.get("score", 0) >= 50 and HN_KEYWORDS.search(d.get("title", "")):
            out.append({"id": f"hn_{i}", "src": "HN", "bucket": "general", "title": d["title"], "url": f"https://news.ycombinator.com/item?id={i}",
                        "score": d["score"], "comments": d.get("descendants", 0), "text": "", "gem": False})
    return out


# ---- GitHub releases ----
def fetch_releases(now=None):
    now = now or datetime.now(timezone.utc)
    h = {"accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        h["authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    rel = json.loads(http("https://api.github.com/repos/anthropics/claude-code/releases?per_page=10", headers=h))
    cutoff = now - timedelta(hours=36)
    return [{"id": f"gh_{r['id']}", "src": "claude-code release", "bucket": "claude", "title": r["name"] or r["tag_name"], "url": r["html_url"],
             "score": 0, "comments": 0, "text": (r.get("body") or "")[:3000], "gem": False}
            for r in rel if not r.get("draft") and datetime.fromisoformat(r["published_at"].replace("Z", "+00:00")) >= cutoff]


# ---- Gemini ----
def gemini_json(prompt):
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    last = None
    for attempt in range(3):
        try:
            txt = http(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent", json.dumps(body).encode(),
                       {"x-goog-api-key": os.environ["GOOGLE_API_KEY"], "content-type": "application/json"})
            cand = json.loads(txt)["candidates"][0]
            print(f"GEMINI finishReason={cand.get('finishReason')}")
            return json.loads(cand["content"]["parts"][0]["text"])
        except urllib.error.HTTPError as e:
            last = f"{e.code} {e.read().decode()[:300]}"
            if e.code not in (429, 500, 503):
                break
            time.sleep(20 * (attempt + 1))
    raise RuntimeError("gemini: " + str(last))


def score_prompt(items):
    rows = [{"id": i["id"], "src": i["src"], "title": i["title"], "votes": i["score"], "gem": i["gem"], "text": i["text"][:700 if not i["gem"] else 2200]}
            for i in items]
    return (
        "You curate a daily digest for a Claude Code power user. Keep only: tips, recommendations, trends, AI advances, "
        "new features, must-do actions (breaking changes, deadlines, security), useful GitHub repos. Drop memes, complaints, "
        "self-promotion without substance, and chatter. "
        f"For each item return score 0-10 for usefulness, category from {CATEGORIES}, and a one-sentence summary (max 25 words) "
        "stating what to know or do. For items with gem=true the post itself is unpopular: score the insight in the TOP COMMENTS "
        "(a technique, correction, benchmark, warning) and summarize that insight; score 0-3 if the comments are only banter or opinion. "
        "Return one entry for EVERY id in ITEMS, including items you would drop (score those 0-3 with an empty summary); never omit an id. "
        'Return JSON: {"items":[{"id":..,"score":..,"category":..,"summary":..}]}. '
        f"ITEMS: {json.dumps(rows)}")


def select(items, ratings):
    """Fill SLOTS per bucket from items scored >= THRESHOLD, plus 1 gem scored >= GEM_THRESHOLD. Slots are never lent across buckets."""
    by = {i["id"]: i for i in items}
    scored = []
    for r in ratings:
        it = by.get(r.get("id"))
        if it:
            scored.append({**it, "category": r.get("category", "trend"), "summary": r.get("summary", ""), "rscore": r.get("score", 0)})
    scored.sort(key=lambda x: -x["rscore"])
    out = []
    for b, n in SLOTS.items():
        out += [x for x in scored if x["bucket"] == b and not x["gem"] and x["rscore"] >= THRESHOLD][:n]
    out += [x for x in scored if x["gem"] and x["rscore"] >= GEM_THRESHOLD][:1]
    return out


# ---- Telegram ----
def build_messages(picked, limit=3900):
    e = html.escape
    def line(i):
        return f'• <a href="{e(i["url"])}">{e(i["title"][:110])}</a> <i>({e(i["src"])})</i>\n  {e(i["summary"])}'
    blocks = []
    for b in ("claude", "auto", "general", "gem"):
        its = [i for i in picked if i["bucket"] == b]
        if its:
            blocks.append(f"<b>{e(LABELS[b])}</b>\n" + "\n".join(line(i) for i in its))
    if not blocks:
        return ["Nothing above threshold today."]
    msgs, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 2 > limit:
            msgs.append(cur)
            cur = ""
        cur += ("\n\n" if cur else "") + b[:limit]
    return msgs + [cur]


def send(msgs):
    for m in msgs:
        http(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage", urllib.parse.urlencode(
            {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": m, "parse_mode": "HTML", "disable_web_page_preview": "true"}).encode())


def load_state():
    try:
        return json.load(open(STATE))
    except FileNotFoundError:
        return {"seen": []}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    st["seen"] = st["seen"][-4000:]
    json.dump(st, open(STATE, "w"), indent=1)


MANILA = timezone(timedelta(hours=8))


def today(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(MANILA).date().isoformat()


def main(dry=False, force=False, now=None):
    st = load_state()
    if not dry and not force and st.get("last_sent") == today(now):
        print(f"skip: digest already sent for {today(now)} (use --force to resend)")
        return
    errs, items = [], []
    for name, fn in (("reddit", fetch_reddit), ("hn", fetch_hn), ("releases", fetch_releases)):
        try:
            items += fn()
        except Exception as ex:
            errs.append(f"{name}: {ex}")
            traceback.print_exc()
    top_ids = {i["id"] for i in items}
    try:
        gems = fetch_gems(top_ids | set(st["seen"]))
    except Exception as ex:
        gems = []
        errs.append(f"gems: {ex}")
        traceback.print_exc()
    items = [i for i in items + gems if dry or i["id"] not in st["seen"]]  # dry run previews everything, ignoring seen state
    print(f"candidates={len(items)} gems={len(gems)} errors={errs}")
    ratings = gemini_json(score_prompt(items)).get("items", []) if items else []
    by = {i["id"]: i for i in items}
    print("SCORES " + " ".join(f"{by[r['id']]['bucket']}{'*' if by[r['id']]['gem'] else ''}:{r.get('score')}" for r in ratings if r.get("id") in by)
          + f" unrated={len(items) - sum(1 for r in ratings if r.get('id') in by)}")
    picked = select(items, ratings)
    msgs = build_messages(picked)
    if errs:
        msgs.append("<b>Feed errors</b>\n" + html.escape("\n".join(errs))[:1500])
    print(f"picked={len(picked)} msgs={len(msgs)}")
    print("\n---\n".join(msgs))
    if dry:
        return
    send(msgs)
    st["last_sent"] = today(now)
    st["seen"] += [i["id"] for i in items]
    save_state(st)


if __name__ == "__main__":
    main(dry="--dry" in sys.argv, force="--force" in sys.argv)
