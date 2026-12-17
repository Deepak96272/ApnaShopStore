import json
import os
import urllib.error
import urllib.request

TOK = os.environ["VERCEL_TOKEN"]
TEAM = "team_qOZSme2z72fL8C1A5WQyuTjq"


def api(method, path, body=None):
    url = "https://api.vercel.com" + path + ("&" if "?" in path else "?") + "teamId=" + TEAM
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
        headers={"Authorization": "Bearer " + TOK, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            b = r.read()
            try:
                return r.status, json.loads(b.decode() or "{}")
            except Exception:
                return r.status, {"raw": b.decode(errors="replace")[:200]}
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except Exception:
            return e.code, {"raw": e.read().decode()[:400]}


# apne bekar projects delete (sirf ye2 — baaki kisi ko chhuna nahi)
st, prjs = api("GET", "/v9/projects?limit=50")
allp = prjs.get("projects", []) if st == 200 else []
by_name = {p.get("name"): p.get("id") for p in allp}
for name in ["web2apk", "web2apkapp"]:
    pid = by_name.get(name)
    if not pid:
        print("skip (not found):", name)
        continue
    st, r = api("DELETE", "/v9/projects/" + pid)
    print("delete", name, pid, "->", st, str(r)[:100])

st, prjs = api("GET", "/v9/projects?limit=50")
print("remaining projects:", sorted(p.get("name") for p in prjs.get("projects", [])) if st == 200 else st)

# winner live hai confirm
try:
    req = urllib.request.Request("https://web2apkbuilder.vercel.app/",
        headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode(errors="replace")
    ok = all(m in body for m in ("Web2APK", "/api/convert", "Website URL"))
    print("winner verify:", r.status, "markers_ok=", ok, "len", len(body))
except Exception as e:
    print("winner verify FAIL:", e)
print("DONE")
