"""Folio download counter. Runs hourly on GitHub Actions.
GitHub's download_count restarts whenever a release file is replaced (every Folio update replaces them in place), so this
keeps a running total per file: when a file's asset id changes, the old upload's last count is banked as 'retired'.
Real = total - our own downloads (self.json) + downloads known from before tracking (baseline in self.json).
Newest = copies that updated themselves to the newest release (2026-12-30): its full + small update files. A copy INSTALLED at the
newest version has nothing to fetch, so it only shows up when the next release is out."""
import calendar, json, os, sys, time, urllib.request
REPOS = ["folio-browser/desktop", "folio-browser/android"]  # 2026-12-18: phone added
CAT = {"Folio-Setup.exe": ("downloads", "windows"), "Folio-linux-x86_64.tar.xz": ("downloads", "linux"),
       "Folio-161.0-windows-x86_64.complete.mar": ("updates", "windows"), "Folio-161.0-linux-x86_64.complete.mar": ("updates", "linux")}
def cat_of(name):
    if name in CAT: return CAT[name]
    if name.endswith(".complete.mar"): return ("updates", "windows" if "windows" in name else "linux")
    if name.endswith(".exe"): return ("downloads", "windows")
    if name.endswith(".tar.xz"): return ("downloads", "linux")
    if name == "Folio-android-update.apk" or name.startswith("Folio-android-from-"): return ("updates", "android")  # 0.3b on: the phone app updates itself from its own file, or a small patch
    if name.endswith(".apk"): return ("downloads", "android")
    return None
def get(url):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "folio-stats",
                                               **({"Authorization": "Bearer " + os.environ["GH_TOKEN"]} if os.environ.get("GH_TOKEN") else {})})
    return json.load(urllib.request.urlopen(req, timeout=30))
def newest_updates(rels, mine):
    """Per system: the newest release that has update files, and how many copies fetched one. Phone: only the small patches count,
    Folio-android-update.apk is the same app as the normal download and people pick it by hand (449 in 0.3b, from 26 older copies).
    None = that release cannot tell us."""
    out = {}
    for o in ("windows", "linux", "android"):
        def ours(name):
            if o == "android": return name.startswith("Folio-android-from-")
            return name.endswith(".mar") and f"-{o}-" in name
        def has(r): return any(ours(a["name"]) or (o == "android" and a["name"].endswith(".apk")) for a in r["assets"])
        rs = [r for r in rels if not r.get("draft") and has(r)]
        if not rs: out[o] = None; continue
        r = max(rs, key=lambda r: r["published_at"]); files = [a["download_count"] for a in r["assets"] if ours(a["name"])]
        own = mine.get("own_installs", {}).get(o, 0) + mine.get("self_newest", {}).get(r["tag_name"], {}).get(o, 0)
        out[o] = {"v": r["tag_name"], "n": max(0, sum(files) - own)} if files else None
    return out
def stars_now(before):
    """GitHub stars per repo (2026-12-30). If GitHub does not answer, keep the last known number: stars must never stop the counting."""
    out = {}
    for repo in REPOS:
        k = repo.split("/")[1]
        try: out[k] = get(f"https://api.github.com/repos/{repo}")["stargazers_count"]
        except Exception as e: out[k] = before.get(k); print("stars not read:", k, e, file=sys.stderr)
    return out
state = json.load(open("state.json")) if os.path.exists("state.json") else {"files": {}, "history": [], "uploads": []}
self_ = json.load(open("self.json"))
times = self_.setdefault("self_history", [])
def self_at(t):
    out = {}
    for when, s in times:
        if when <= t: out = s
    return out
def real_of(raw, mine):
    raw = {"downloads_android": 0, "updates_android": 0, **raw}
    return {k: max(0, v - mine.get(k, 0)) + self_.get("baseline", {}).get(k, 0) for k, v in raw.items()}
def note_self(t):           # remember when self changed (by hand: now; robots: when the run started)
    if not times or times[-1][1] != self_["self"]: times.append([max(t, times[-1][0]) if times else t, dict(self_["self"])])
RELS = [r for REPO in REPOS for r in get(f"https://api.github.com/repos/{REPO}/releases?per_page=100")]
newest = newest_updates(RELS, self_)
for rel in RELS:
    for a in rel["assets"]:
        c = cat_of(a["name"])
        if not c: continue
        key = rel["tag_name"] + "/" + a["name"] if c[1] != "android" else "android/" + rel["tag_name"] + "/" + a["name"]
        f = state["files"].setdefault(key, {"id": a["id"], "count": 0, "retired": 0, "kind": c[0], "os": c[1]})
        if f["id"] != a["id"]:          # the file was replaced by a new upload: bank the old upload's count
            f["retired"] += f["count"]; f["id"] = a["id"]; f["count"] = 0
            state["uploads"].append({"t": a["created_at"], "file": key})
            if c[0] == "updates":          # Sammy's own copies fetch every update too
                for k, n in self_.get("own_installs", {}).items():
                    if k == c[1]: self_.setdefault("self", {}).setdefault(f"updates_{k}", 0); self_["self"][f"updates_{k}"] += n
        f["count"] = a["download_count"]
# Our test robots download the public release: subtract them HERE, or they show as real people and the number drops later when
# someone fixes self.json by hand (184 -> 177 on 2026-12-22). Read AFTER the release counts. While a run is under 10 minutes
# old nothing is published, so its download is never shown and never subtracted before GitHub has counted it.
seen = self_.setdefault("robot_runs", [])
for run in get("https://api.github.com/repos/folio-browser/folio-robots/actions/workflows/robots.yml/runs?per_page=30")["workflow_runs"]:
    if run["id"] in seen: continue
    if time.time() - calendar.timegm(time.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ")) < 600:
        print("robot run in progress, holding"); sys.exit(0)
    title = run["display_title"]           # "robots <tag> from <repo>"; runs before 2026-12-22 are just "robots"
    if " from " in title and title.split(" from ")[1] not in REPOS: seen.append(run["id"]); continue
    jobs = get(run["jobs_url"] + "?per_page=100")["jobs"]
    if any(j["name"] == "folio" and j["conclusion"] == "success" for j in jobs):
        for system, o in (("ubuntu", "linux"), ("windows", "windows")):
            if any(j["name"].startswith(system) for j in jobs):
                self_["self"][f"downloads_{o}"] = self_["self"].get(f"downloads_{o}", 0) + 1
        note_self(run["created_at"])
    seen.append(run["id"])
tot = {f"{k}_{o}": 0 for k in ("downloads", "updates") for o in ("windows", "linux")}
tot["downloads_android"] = tot["updates_android"] = 0
for f in state["files"].values(): tot[f"{f['kind']}_{f['os']}"] += f["retired"] + f["count"]
real = {k: max(0, v - self_.get("self", {}).get(k, 0)) + self_.get("baseline", {}).get(k, 0) for k, v in tot.items()}
# History: each point subtracts only the test downloads that had happened BY THEN (self.json self_history = [time, self]).
# Until 2026-12-22 today's total was taken off every past day, so the old chart was too low.
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
note_self(now)
prev = state["history"][-1]["real"] if state["history"] else None
prev_new = state["history"][-1].get("newest") if state["history"] else None
if not state["history"] or state["history"][-1]["raw"] != tot or prev_new != newest: state["history"].append({"t": now, "raw": tot, "newest": newest})
later = real                # walking backwards: the past is never higher than what came after it
for h in reversed(state["history"]):
    later = h["real"] = {k: min(v, later.get(k, v)) for k, v in real_of(h["raw"], self_at(h["t"])).items()}
shown = [h for i, h in enumerate(state["history"]) if not i or h["real"] != state["history"][i - 1]["real"] or h.get("newest") != state["history"][i - 1].get("newest")]
state["checked"] = now
stars = state["stars"] = stars_now(state.get("stars", {}))
json.dump(state, open("state.json", "w"), indent=1); json.dump(self_, open("self.json", "w"), indent=1)
json.dump({"checked": now, "real": real, "raw": tot, "newest": newest, "stars": stars,
           "files": {k: {"id": f["id"], "retired": f["retired"], "kind": f["kind"], "os": f["os"]} for k, f in state["files"].items()}, "self": self_.get("self", {}), "baseline": self_.get("baseline", {}),
           "history": shown, "uploads": state["uploads"][-30:]}, open("stats.json", "w"), indent=1)
# Phone ping (ntfy): at most one an hour, with everything new since the last one (2026-12-30: 177 pings in 12 h, the free limit is 250 a
# day and is shared with reply-ping). Remembered in state["ping"] only once it was really sent, so a refused ping is tried again.
topic = os.environ.get("NTFY_TOPIC")
last = state.get("ping") or ({"t": 0, "real": prev, "newest": prev_new} if prev else None)
if topic and last and time.time() - last["t"] >= 3600:
    prev, prev_new = last["real"], last["newest"]
    up = {k: real[k] - prev.get(k, 0) for k in real if k.startswith("downloads") and real[k] > prev.get(k, 0)}
    for o, x in newest.items():     # a new release starts from 0
        was = (prev_new or {}).get(o)
        n = x["n"] - (was["n"] if was and was["v"] == x["v"] else 0) if x and prev_new else 0
        if n > 0: up[f"updates_{o}"] = n
    if up:
        names = {"downloads_windows": "Windows download", "downloads_linux": "Linux download",
                 "updates_windows": "Windows install updated", "updates_linux": "Linux install updated", "updates_android": "Android install updated", "downloads_android": "Android download"}
        lines = [f"+{n} {names[k]}{'s' if n > 1 and 'download' in k else ''}" for k, n in up.items()]
        body = "\n".join(lines) + f"\nTotal: {real['downloads_windows'] + real['downloads_linux'] + real['downloads_android']} downloads, " \
               f"{sum(x['n'] for x in newest.values() if x)} updated to the newest version"
        fresh = sum(n for k, n in up.items() if k.startswith("downloads"))
        req = urllib.request.Request("https://ntfy.sh/" + topic, data=body.encode(), method="POST",
                                     headers={"Title": f"Folio: +{fresh} download{'s' if fresh != 1 else ''}" if fresh else "Folio: someone updated", "Tags": "tada", "Priority": "4", "Click": "https://folio-browser.github.io/stats/"})
        try:
            urllib.request.urlopen(req, timeout=20)
            state["ping"] = {"t": int(time.time()), "real": real, "newest": newest}
            json.dump(state, open("state.json", "w"), indent=1)
        except Exception as e: print("ping not sent:", e, file=sys.stderr)  # a failed ping must never stop the counting
print(json.dumps({**real, "newest": newest}))
