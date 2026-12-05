"""One-off probe: how Composio REST behaves from a runner. Prints shapes, never secrets."""
import json, os, urllib.request

KEY = os.environ["COMPOSIO_API_KEY"]
BASE = "https://backend.composio.dev"


def call(method, path, body=None):
    req = urllib.request.Request(
        BASE + path, method=method, headers={"x-api-key": KEY, "content-type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]


def shape(o, d=0):
    if isinstance(o, dict) and d < 3:
        return {k: shape(v, d + 1) for k, v in list(o.items())[:12]}
    if isinstance(o, list):
        return [len(o), shape(o[0], d + 1) if o else None]
    return type(o).__name__


s, accts = call("GET", "/api/v3/connected_accounts?toolkit_slugs=reddit")
print("accounts", s, json.dumps([{k: a.get(k) for k in ("id", "status", "user_id")} for a in accts.get("items", [])] if isinstance(accts, dict) else accts))
items = accts.get("items", []) if isinstance(accts, dict) else []
acct = items[0] if items else {}
base = {"connected_account_id": acct.get("id"), "user_id": acct.get("user_id")}
s, top = call("POST", "/api/v3.1/tools/execute/REDDIT_GET_R_TOP", {**base, "arguments": {"subreddit": "ClaudeCode", "t": "week", "limit": 3}})
print("top", s, json.dumps(shape(top)))
s, saved = call("POST", "/api/v3.1/tools/execute/REDDIT_LIST_USER_ACTIVITY", {**base, "arguments": {"activity_type": "saved", "limit": 3}})
print("saved", s, json.dumps(shape(saved)) if s == 200 else saved)
