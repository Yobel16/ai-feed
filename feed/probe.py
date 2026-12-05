import json
from feed import feed as f

for sub in ["automation", "ai_automation", "mcp", "AI_Agents", "ChatGPTCoding", "LocalLLaMA"]:
    try:
        r = f.reddit_tool("REDDIT_GET_R_TOP", {"subreddit": sub, "t": "day", "limit": 5})
        ch = f.find_children(r)
        print("TOP", sub, None if ch is None else [(c["data"].get("score"), c["data"].get("num_comments"), c["data"].get("title", "")[:50]) for c in ch])
    except Exception as e:
        print("TOP", sub, "ERR", str(e)[:200])
for slug in ["REDDIT_GET_R_HOT", "REDDIT_GET_R_NEW", "REDDIT_RETRIEVE_REDDIT_POST"]:
    try:
        r = f.reddit_tool(slug, {"subreddit": "ClaudeCode", "limit": 3})
        ch = f.find_children(r)
        print("SLUG", slug, None if ch is None else [(c["data"].get("score"), c["data"].get("num_comments")) for c in ch], "" if ch else str(r)[:300])
    except Exception as e:
        print("SLUG", slug, "ERR", str(e)[:300])
try:
    top = f.find_children(f.reddit_tool("REDDIT_GET_R_TOP", {"subreddit": "ClaudeCode", "t": "day", "limit": 1}))[0]["data"]
    r = f.reddit_tool("REDDIT_RETRIEVE_POST_COMMENTS", {"article": top["id"], "subreddit": "ClaudeCode", "limit": 3, "sort": "top"})
    def shape(o, d=0):
        if isinstance(o, dict) and d < 6:
            return {k: shape(v, d + 1) for k, v in list(o.items())[:12]}
        if isinstance(o, list):
            return [len(o), shape(o[0], d + 1) if o else None]
        return type(o).__name__
    print("COMMENTS", json.dumps(shape(r))[:900])
except Exception as e:
    print("COMMENTS ERR", str(e)[:400])
