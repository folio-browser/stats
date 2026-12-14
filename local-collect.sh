#!/bin/bash
# Runs on Sammy's PC every minute (folio-stats.timer). GitHub's cron is unreliable (never fired 2026-12-14).
# Pushes only when a count changes, or every 15 min to keep "Updated" fresh.
set -e
cd /mnt/ssd/folio-stats
git pull -q --rebase
export GH_TOKEN=$(gh auth token) NTFY_TOPIC=$(cat /mnt/ssd/firefox-build/release/.ntfy-topic)
old=$(python3 -c "import json;s=json.load(open('stats.json'));print(json.dumps([s['raw'],s['real']]),s['checked'])")
python3 collect.py >/dev/null
new=$(python3 -c "import json;s=json.load(open('stats.json'));print(json.dumps([s['raw'],s['real']]))")
age=$(( $(date +%s) - $(date -d "$(echo "$old" | awk '{print $NF}')" +%s) ))
if [ "${old% *}" != "$new" ] || [ $age -gt 900 ]; then
  git add state.json self.json stats.json
  git diff --cached --quiet || { git commit -qm "stats $(date -u +%FT%TZ) (local)"; git push -q || { git pull -q --rebase && git push -q; }; }
else
  git checkout -q -- state.json stats.json
fi
