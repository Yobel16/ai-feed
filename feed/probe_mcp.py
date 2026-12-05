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


s, sid, t = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}})
print("init", s, "sid" if sid else "no-sid", t[:200] if s != 200 else "")
if s == 200:
    rpc("notifications/initialized", sid=sid, rid=None)
    s, _, t = rpc("tools/list", {}, sid, 2)
    print("tools", s, [x["name"] for x in data(t)["result"]["tools"]] if s == 200 else t)
