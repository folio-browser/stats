#!/bin/bash
# Runs on Sammy's PC every minute (folio-stats.timer). GitHub's cron is unreliable (never fired 2026-12-14).
# Pushes only when a count changes, or every run to keep "Updated" fresh.
set -e
cd "$(dirname "$(readlink -f "$0")")"  # its own clean clone: edits in another copy can't block the pull
# No internet is not an error: skip this minute quietly.
timeout 8 bash -c '</dev/tcp/github.com/443' 2>/dev/null || { echo "offline, skipped"; exit 0; }
# Leftovers of a run that died halfway would block the pull forever. They are recounted below, so drop them.
git checkout -q -- state.json self.json stats.json
git pull -q --rebase
export GH_TOKEN=$(gh auth token) NTFY_TOPIC=$(cat /mnt/ssd/firefox-build/release/.ntfy-topic)
old=$(python3 -c "import json;s=json.load(open('stats.json'));print(json.dumps([s['raw'],s['real'],s.get('newest'),s.get('stars'),json.load(open('state.json')).get('ping')]),s['checked'])")
python3 collect.py >/dev/null
new=$(python3 -c "import json;s=json.load(open('stats.json'));print(json.dumps([s['raw'],s['real'],s.get('newest'),s.get('stars'),json.load(open('state.json')).get('ping')]))")
age=$(( $(date +%s) - $(date -d "$(echo "$old" | awk '{print $NF}')" +%s) ))
if [ "${old% *}" != "$new" ] || [ $age -gt 900 ]; then
  git add state.json self.json stats.json
  git diff --cached --quiet || { git commit -qm "stats $(date -u +%FT%TZ) (local)"; git push -q || { git pull -q --rebase && git push -q; }; }
else
  git checkout -q -- state.json stats.json self.json
fi

# Every run: put stats.json on the "data" branch via the API (no Pages rebuild, no CDN cache). The page reads it there.
sha=$(gh api "repos/folio-browser/stats/contents/stats.json?ref=data" --jq .sha 2>/dev/null || true)
python3 -c "import json,sys;s=json.load(open('stats.json'));import datetime;s['checked']=datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ');print(json.dumps(s))" | base64 -w0 > /tmp/folio-stats-b64
gh api -X PUT repos/folio-browser/stats/contents/stats.json -f branch=data -f message="live" -F content=@/tmp/folio-stats-b64 ${sha:+-f sha=$sha} >/dev/null
