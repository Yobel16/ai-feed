"""One-off probe: can a runner call Composio Connect MCP with the ck_ consumer key? Prints names only."""
import json, os, urllib.request

URL = "https://connect.composio.dev/mcp"
H = {"x-consumer-api-key": os.environ["COMPOSIO_API_KEY"], "content-type": "application/json",
     "accept": "application/json, text/event-stream"}


def rpc(method, params=None, sid=None, rid=1):
    h = dict(H)
    if sid:
        h["mcp-session-id"] = sid
    body = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({"id": rid} if rid else {})}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = r.read().decode()
            return r.status, r.headers.get("mcp-session-id"), txt
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode()[:400]


def data(txt):
    for line in txt.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:])
    return json.loads(txt)



def shape(o, d=0):
    if isinstance(o, dict) and d < 8:
        return {k: shape(v, d + 1) for k, v in list(o.items())[:14]}
    if isinstance(o, list):
        return [len(o), shape(o[0], d + 1) if o else None]
    return type(o).__name__ if not isinstance(o, str) or len(o) > 40 else o


def run(slug, args):
    s, _, t = rpc("tools/call", {"name": "COMPOSIO_MULTI_EXECUTE_TOOL", "arguments": {
        "tools": [{"tool_slug": slug, "arguments": args}], "sync_response_to_workbench": False,
        "thought": "feed probe", "current_step": "probe"}}, None, 3)
    if s != 200:
        return s, t
    d = data(t)["result"]
    txt = d["content"][0]["text"]
    try:
        j = json.loads(txt)
        r = j["data"]["results"][0]
        return s, {"error": r.get("error"), "shape": shape(r["response"])}
    except Exception:
        return s, txt[:600]


rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}})
print("top", run("REDDIT_GET_R_TOP", {"subreddit": "ClaudeCode", "t": "week", "limit": 3}))
print("saved", run("REDDIT_LIST_USER_ACTIVITY", {"activity_type": "saved", "limit": 3}))
