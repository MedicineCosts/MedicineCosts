#!/bin/bash
# Once a day on the owner's Mac: get new data, rebuild, check, publish. A failed check stops it and the site that is online stays as it is.
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
cd "$(dirname "$0")/.."; exec >> ~/Library/Logs/medicinecosts.log 2>&1
STEP=start; say(){ osascript -e "display notification \"$1\" with title \"MedicineCosts\"" || true; }
LOCK=/tmp/medicinecosts.daily.lock
if ! mkdir "$LOCK" 2>/dev/null; then
  if kill -0 "$(cat "$LOCK/pid" 2>/dev/null || echo 0)" 2>/dev/null; then echo "$(date '+%F %T') already running"; exit 0; fi
fi
echo $$ > "$LOCK/pid"
trap 'c=$?; rm -f "$LOCK/pid"; rmdir "$LOCK" 2>/dev/null || true; if [ $c -ne 0 ]; then echo "$(date "+%F %T") STOPPED at: $STEP"; say "Update stopped at: $STEP. The live site was not changed."; fi' EXIT
caffeinate -i -w $$ &   # keep the Mac awake until this run ends
PY=.venv/bin/python
# FDA every day. Medicaid's prices Wednesday to Friday, or when the last look is 6 days old. Medicare, Orange Book and the rest every 28 days.
MODES=$($PY - <<'P'
import json
from datetime import date
s = json.load(open("data/last_checked.json"))["sources"]; old = lambda k: (date.today() - date.fromisoformat(s[k]["checked"])).days
out = ["weekly" if (date.today().isoweekday() in (3, 4, 5) and old("nadac") >= 1) or old("nadac") >= 6 else "daily"]
print(*(out + (["monthly"] if max(old("partd"), old("orangebook"), old("ful")) >= 28 else [])))
P
)
echo; echo "$(date '+%F %T') update: $MODES"
BAD=
for m in $MODES; do
  STEP="getting the data ($m)"; $PY scripts/update.py $m || true
  R=$($PY -c 'import json; print(*json.load(open("data/last_checked.json"))["failed"])'); BAD="$BAD $R"
  case " $R " in *" parse_nadac.py "*|*" match.py "*|*" build_site.py "*|*" checks.py "*|*" audit.py "*|*" audit_rankings.py "*) STEP="checking the new data ($R)"; exit 1;; esac
done
STEP="publishing"; ./scripts/publish.sh
STEP="saving the price history"; git add data/history data/state data/molecules data/last_checked.json
git diff --cached --quiet || { git commit -qm "Data update"; git pull -q --rebase --autostash; git push -q; }
BAD=$(echo $BAD); [ -z "$BAD" ] || say "Published, but these sources did not answer: $BAD. Their last good data stays."
echo "$(date '+%F %T') done"
