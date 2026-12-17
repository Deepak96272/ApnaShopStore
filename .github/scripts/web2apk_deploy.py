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
MY_MARKERS = ["Web2APK", "/api/convert", "Website URL"]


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


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.geturl(), r.read().decode(errors="replace")


# ---- diagnostics: purana project
st, proj = api("GET", "/v9/projects/web2apk")
print("DIAG project web2apk:", st)
if st == 200:
    keep = {k: proj.get(k) for k in
            ("id", "name", "alias", "ssoProtection", "password", "createdAt",
             "framework", "serverlessFunctionRegion") if k in proj}
    print("  ", json.dumps(keep)[:600])
st, prjs = api("GET", "/v9/projects?limit=50")
if st == 200:
    print("DIAG team projects:", [p.get("name") for p in prjs.get("projects", [])])
st, deps = api("GET", "/v6/deployments?limit=5")
if st == 200:
    for d in deps.get("deployments", [])[:5]:
        print("DIAG dep:", d.get("name"), d.get("readyState"), d.get("target"), d.get("url"),
              "aliases=", d.get("aliases"))

# ---- files
files = {}
for n in ["api/index.py", "requirements.txt", "vercel.json"]:
    req = urllib.request.Request(GH_RAW + n, headers={"Authorization": "token " + GH_PAT})
    with urllib.request.urlopen(req, timeout=30) as r:
        files[n] = r.read().decode()
    print("fetched", n, len(files[n]))

env = [
    {"key": "GH_TOKEN", "value": GH_PAT, "target": ["production"], "type": "plain"},
    {"key": "GH_OWNER", "value": "Deepak96272", "target": ["production"], "type": "plain"},
    {"key": "GH_REPO", "value": "Web2Apk", "target": ["production"], "type": "plain"},
]


def setup_and_deploy(name):
    st, p = api("POST", "/v9/projects", {"name": name})
    print("create", name, "->", st, p.get("id") or p.get("error") or str(p)[:150])
    if st >= 400 and st != 409:
        return None
    for e in env:
        st, r = api("POST", "/v9/projects/%s/env" % name, e)
        if st >= 400:
            print("  env", e["key"], st, str(r)[:80])
    payload = {
        "name": name,
        "files": [{"file": n, "data": base64.b64encode(c.encode()).decode(), "encoding": "base64"}
                  for n, c in files.items()],
        "projectSettings": {"framework": None},
        "target": "production",
    }
    st, dep = api("POST", "/v13/deployments", payload)
    if st >= 400:
        print("  deploy create FAIL", st, str(dep)[:250])
        return None
    did = dep["id"]
    print("  deployment:", did)
    for i in range(70):
        time.sleep(5)
        st, d = api("GET", "/v13/deployments/" + did)
        s = d.get("readyState")
        if s == "READY":
            print("  READY url:", d.get("url"), "aliases:", d.get("aliases"))
            return name
        if s in ("ERROR", "CANCELED"):
            print("  deployment", s, str(d.get("errorMessage") or "")[:200])
            return None
    print("  timeout")
    return None


def verify(name):
    try:
        st, final, body = fetch("https://%s.vercel.app/" % name)
    except urllib.error.HTTPError as e:
        print("verify", name, "HTTP", e.code)
        return False
    except Exception as e:
        print("verify", name, "err", e)
        return False
    hits = [m for m in MY_MARKERS if m in body]
    print("verify", name, st, "len", len(body), "markers", hits, "final", final)
    return len(hits) == len(MY_MARKERS)


WIN = None
# pehle current project try karo (agar domain actually mila ho)
if verify("web2apk"):
    WIN = "web2apk"
else:
    for c in ["web2apkapp", "web2apkbuilder", "site2apk", "webtoapk",
              "url2apk", "web2apktool", "apnaweb2apk", "web2apkstore"]:
        if setup_and_deploy(c) and verify(c):
            WIN = c
            break

if WIN:
    print("WINNER:", WIN, "https://%s.vercel.app/" % WIN)
else:
    raise SystemExit("no working name found")
print("DONE")
