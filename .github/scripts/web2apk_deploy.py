import base64
import json
import os
import time
import urllib.error
import urllib.request

TOK = os.environ["VERCEL_TOKEN"]
TEAM = "team_qOZSme2z72fL8C1A5WQyuTjq"
GH_PAT = os.environ["GH_PAT"]
GH_RAW = "https://raw.githubusercontent.com/Deepak96272/Web2Apk/main/"


def api(method, path, body=None):
    url = "https://api.vercel.com" + path + ("&" if "?" in path else "?") + "teamId=" + TEAM
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
        headers={"Authorization": "Bearer " + TOK, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except Exception:
            return e.code, {"raw": e.read().decode()[:400]}


def gh_raw(name):
    req = urllib.request.Request(GH_RAW + name, headers={"Authorization": "token " + GH_PAT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode()


# 1) project create (409 = pehle se hai, chalta hai)
st, proj = api("POST", "/v9/projects", {"name": "web2apk"})
print("project create:", st, proj.get("id") or proj.get("error") or proj.get("raw", "")[:200])
if st >= 400 and st != 409:
    raise SystemExit("project create failed")

# 2) env vars (deploy INKE BAAD)
env = [
    {"key": "GH_TOKEN", "value": GH_PAT, "target": ["production"], "type": "plain"},
    {"key": "GH_OWNER", "value": "Deepak96272", "target": ["production"], "type": "plain"},
    {"key": "GH_REPO", "value": "Web2Apk", "target": ["production"], "type": "plain"},
]
for e in env:
    st, r = api("POST", "/v9/projects/web2apk/env", e)
    print("env", e["key"], "POST:", st, "" if st < 400 else str(r)[:150])

st, r = api("GET", "/v9/projects/web2apk/env")
items = r if isinstance(r, list) else ((r.get("env") or r.get("environments") or []) if isinstance(r, dict) else [])
print("env keys now:", sorted({i.get("key") for i in items if isinstance(i, dict)}))

# 3) files fetch (repo private -> raw + PAT)
files = {}
for n in ["api/index.py", "requirements.txt", "vercel.json"]:
    files[n] = gh_raw(n)
    print("fetched", n, len(files[n]), "bytes")

# 4) deploy (inline base64 — ApnaShopStore wala pattern)
payload = {
    "name": "web2apk",
    "files": [{"file": n, "data": base64.b64encode(c.encode()).decode(), "encoding": "base64"}
              for n, c in files.items()],
    "projectSettings": {"framework": None},
    "target": "production",
}
st, dep = api("POST", "/v13/deployments", payload)
if st >= 400:
    raise SystemExit("deploy create failed %s: %s" % (st, json.dumps(dep)[:400]))
did = dep["id"]
print("deployment:", did)

# 5) READY ka wait
for i in range(70):
    time.sleep(5)
    st, d = api("GET", "/v13/deployments/" + did)
    s = d.get("readyState")
    print("state:", s)
    if s == "READY":
        print("READY — live:", d.get("url"))
        break
    if s in ("ERROR", "CANCELED"):
        raise SystemExit("deployment " + str(s))
else:
    raise SystemExit("timeout waiting for READY")
print("DONE")
