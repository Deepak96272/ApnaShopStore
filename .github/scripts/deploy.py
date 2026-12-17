import os, json, urllib.request, urllib.error
TOK = os.environ["VERCEL_TOKEN"]
TEAM = "team_qOZSme2z72fL8C1A5WQyuTjq"
PID = "prj_fcGeziMReDuf5t3OrZUORx2OtJCN"  # harsh-electric-watch-house (OLD)
url = f"https://api.vercel.com/v9/projects/{PID}?teamId={TEAM}"
req = urllib.request.Request(url, method="DELETE", headers={"Authorization": f"Bearer {TOK}"})
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        print("DELETE", r.status, r.read().decode()[:300])
except urllib.error.HTTPError as e:
    body = e.read().decode()[:400]
    print("DELETE", e.code, body)
    if e.code == 404:
        print("project pehle se nahi mila - already gone?")
        raise SystemExit(0)
    raise SystemExit(1)
print("OLD PROJECT DELETED OK")
