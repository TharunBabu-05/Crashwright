import json
import os
import urllib.error
import urllib.request

URL = os.environ["CRASHWRIGHT_URL"]
TOKEN = os.environ["CRASHWRIGHT_TOKEN"]
BODY = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "map_summary", "arguments": {"map": "../ssm/token"}}}).encode()


def send(label, headers=None, method="POST", data=BODY):
    h = {"content-type": "application/json", **(headers or {})}
    rq = urllib.request.Request(URL, data=data if method == "POST" else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(rq, timeout=20) as r:
            print(f"{label:<34} {r.status} {r.read()[:110].decode()}")
    except urllib.error.HTTPError as e:
        print(f"{label:<34} {e.code} {e.read()[:110].decode()}")


auth = {"authorization": f"Bearer {TOKEN}"}
send("no token")
send("wrong token", {"authorization": "Bearer " + "0" * len(TOKEN)})
send("right token, browser origin", {**auth, "origin": "https://evil.example"})
send("right token, GET", auth, method="GET")
send("right token, path traversal name", auth)
