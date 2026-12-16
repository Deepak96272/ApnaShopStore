import os, json, base64, time, urllib.request, urllib.error
TOK = os.environ["VERCEL_TOKEN"]
PRJ = os.environ["VERCEL_PROJECT_ID"]
TEAM = "team_qOZSme2z72fL8C1A5WQyuTjq"

def api(method, path, body=None):
    url = f"https://api.vercel.com{path}" + ("&" if "?" in path else "?") + f"teamId={TEAM}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
        headers={"Authorization": f"Bearer {TOK}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except Exception:
            return e.code, {"raw": e.read().decode()[:400]}

files = {n: open(n).read() for n in ["api/index.py", "requirements.txt", "vercel.json"]}
payload = {"name": "harsh-electric-watch-house",
           "files": [{"file": n, "data": base64.b64encode(c.encode()).decode(),
                      "encoding": "base64"} for n, c in files.items()],
           "projectSettings": {"framework": None}, "target": "production"}
st, dep = api("POST", "/v13/deployments", payload)
if st >= 400:
    raise SystemExit(f"create failed {st}: {json.dumps(dep)[:300]}")
did = dep["id"]
print("deployment:", did)
for i in range(70):
    time.sleep(5)
    st, d = api("GET", f"/v13/deployments/{did}")
    s = d.get("readyState")
    if s == "READY":
        print("READY — live:", d.get("url"))
        break
    if s in ("ERROR", "CANCELED"):
        raise SystemExit(f"deployment {s}")
else:
    raise SystemExit("timeout waiting for READY")
