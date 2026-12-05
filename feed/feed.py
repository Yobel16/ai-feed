"""Daily AI feed: Reddit (via Composio Connect MCP) + HN + claude-code releases -> Gemini -> Telegram."""
import html, json, os, re, sys, time, traceback, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = os.path.join(os.path.dirname(__file__), "..", "state", "seen.json")
SUBS = ["ClaudeCode", "ClaudeAI"]
THRESHOLD = 7
MAX_ITEMS = 15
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
    """Reddit listings nest 'children' at varying depth; find the first list."""
    if isinstance(o, dict):
        c = o.get("children")
        if isinstance(c, list) and all(isinstance(x, dict) and "data" in x for x in c):
            return c
        for v in o.values():
            r = find_children(v)
            if r is not None:
                return r
    return None


def norm_reddit(child):
    d = child.get("data", {})
    if not d.get("id"):
        return None
    link = "https://www.reddit.com" + d.get("permalink", "")
    title = d.get("title") or d.get("link_title") or "(comment)"
    return {"id": "r_" + d["id"], "src": "r/" + d.get("subreddit", "?"), "title": title, "url": link,
            "score": d.get("score", 0), "comments": d.get("num_comments", 0),
            "text": (d.get("selftext") or d.get("body") or "")[:2500], "ext": None if d.get("is_self") else d.get("url")}


def find_after(o):
    if isinstance(o, dict):
        if isinstance(o.get("after"), str):
            return o["after"]
        for v in o.values():
            r = find_after(v)
            if r:
                return r
    return None


def fetch_reddit(pages=5, per_page=8):
    """Composio inlines only small responses (large ones come back as a truncated 'data_preview'), so page in small chunks."""
    items = []
    for sub in SUBS:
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


def fetch_saved(username):
    resp = reddit_tool("REDDIT_LIST_USER_ACTIVITY", {"username": username, "activity_type": "saved", "limit": 25})
    return [x for x in map(norm_reddit, find_children(resp) or []) if x]


# ---- Hacker News ----
def fetch_hn():
    ids = json.loads(http("https://hacker-news.firebaseio.com/v0/topstories.json"))[:60]
    out = []
    for i in ids:
        d = json.loads(http(f"https://hacker-news.firebaseio.com/v0/item/{i}.json"))
        if d and d.get("type") == "story" and d.get("score", 0) >= 50 and HN_KEYWORDS.search(d.get("title", "")):
            out.append({"id": f"hn_{i}", "src": "HN", "title": d["title"], "url": f"https://news.ycombinator.com/item?id={i}",
                        "score": d["score"], "comments": d.get("descendants", 0), "text": "", "ext": d.get("url")})
    return out


# ---- GitHub releases ----
def fetch_releases(now=None):
    now = now or datetime.now(timezone.utc)
    h = {"accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        h["authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    rel = json.loads(http("https://api.github.com/repos/anthropics/claude-code/releases?per_page=10", headers=h))
    cutoff = now - timedelta(hours=36)
    return [{"id": f"gh_{r['id']}", "src": "claude-code release", "title": r["name"] or r["tag_name"], "url": r["html_url"],
             "score": 0, "comments": 0, "text": (r.get("body") or "")[:3000], "ext": None}
            for r in rel if not r.get("draft") and datetime.fromisoformat(r["published_at"].replace("Z", "+00:00")) >= cutoff]


# ---- Gemini ----
def gemini_json(prompt):
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    last = None
    for attempt in range(3):
        try:
            txt = http(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent", json.dumps(body).encode(),
                       {"x-goog-api-key": os.environ["GOOGLE_API_KEY"], "content-type": "application/json"})
            return json.loads(json.loads(txt)["candidates"][0]["content"]["parts"][0]["text"])
        except urllib.error.HTTPError as e:
            last = f"{e.code} {e.read().decode()[:300]}"
            if e.code not in (429, 500, 503):
                break
            time.sleep(20 * (attempt + 1))
    raise RuntimeError("gemini: " + str(last))


def score_prompt(items, saved):
    rows = [{"id": i["id"], "src": i["src"], "title": i["title"], "score": i["score"], "text": i["text"][:600]} for i in items]
    srows = [{"id": i["id"], "src": i["src"], "title": i["title"], "text": i["text"]} for i in saved]
    return (
        "You curate a daily digest for a Claude Code power user. Keep only: tips, recommendations, trends, AI advances, "
        "new features, must-do actions (breaking changes, deadlines, security), useful GitHub repos. Drop memes, complaints, "
        "self-promotion without substance, and chatter.\n"
        f"For each item in ITEMS return score 0-10 for usefulness, category from {CATEGORIES}, and a one-sentence summary (max 25 words) "
        "stating what to know or do. For each item in SAVED return a 3-5 sentence summary of what it says and why it matters, category, score 10.\n"
        'Return JSON: {"items":[{"id":..,"score":..,"category":..,"summary":..}],"saved":[same fields]}.\n'
        f"ITEMS: {json.dumps(rows)}\nSAVED: {json.dumps(srows)}")


def pick(items, ratings, saved_ids):
    by = {i["id"]: i for i in items}
    out = []
    for r in ratings:
        it = by.get(r.get("id"))
        if it and (r.get("score", 0) >= THRESHOLD or it["id"] in saved_ids):
            out.append({**it, "category": r.get("category", "trend"), "summary": r.get("summary", ""), "rscore": r.get("score", 0)})
    return sorted(out, key=lambda x: -x["rscore"])


# ---- Telegram ----
def build_messages(saved, picked, limit=3900):
    e = html.escape
    def line(i):
        return f'• <a href="{e(i["url"])}">{e(i["title"][:110])}</a> <i>({e(i["src"])})</i>\n  {e(i["summary"])}'
    blocks = []
    if saved:
        blocks.append("<b>Saved on phone</b>\n" + "\n".join(line(i) for i in saved))
    cats = {}
    for i in picked[:MAX_ITEMS]:
        cats.setdefault(i["category"], []).append(i)
    for c, its in cats.items():
        blocks.append(f"<b>{e(c)}</b>\n" + "\n".join(line(i) for i in its))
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
        return {"seen": [], "saved": []}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    st["seen"] = st["seen"][-3000:]
    st["saved"] = st["saved"][-500:]
    json.dump(st, open(STATE, "w"), indent=1)


def main(dry=False):
    st = load_state()
    errs = []
    items = []
    for name, fn in (("reddit", fetch_reddit), ("hn", fetch_hn), ("releases", fetch_releases)):
        try:
            items += fn()
        except Exception as ex:
            errs.append(f"{name}: {ex}")
            traceback.print_exc()
    saved = []
    user = os.environ.get("REDDIT_USERNAME")
    if user:
        try:
            saved = [s for s in fetch_saved(user) if s["id"] not in st["saved"]]
        except Exception as ex:
            errs.append(f"saved: {ex}")
    else:
        errs.append("saved: REDDIT_USERNAME unset")
    saved_ids = {s["id"] for s in saved}
    items = [i for i in items if i["id"] not in st["seen"] and i["id"] not in saved_ids]
    print(f"candidates={len(items)} saved={len(saved)} errors={errs}")
    picked, saved_out = [], []
    if items or saved:
        res = gemini_json(score_prompt(items, saved))
        picked = pick(items, res.get("items", []), set())
        saved_out = pick(saved, res.get("saved", []), saved_ids)
    msgs = build_messages(saved_out, picked)
    if errs:
        msgs.append("<b>Feed errors</b>\n" + html.escape("\n".join(errs))[:1500])
    print(f"picked={len(picked)} saved_out={len(saved_out)} msgs={len(msgs)}")
    if dry:
        print("\n---\n".join(msgs))
        return
    send(msgs)
    st["seen"] += [i["id"] for i in items]
    st["saved"] += [s["id"] for s in saved_out]
    save_state(st)


if __name__ == "__main__":
    main(dry="--dry" in sys.argv)
