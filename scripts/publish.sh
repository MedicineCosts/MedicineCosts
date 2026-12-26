#!/bin/bash
# Build, check and put the site online. Any failed check stops it and the old site stays up.
set -euo pipefail
cd "$(dirname "$0")/.."; R=MedicineCosts/MedicineCosts; T=$(mktemp -d)
.venv/bin/python scripts/build_site.py
.venv/bin/python scripts/checks.py > "$T/a" & A=$!
.venv/bin/python scripts/audit.py > "$T/b" & B=$!
.venv/bin/python scripts/audit_rankings.py > "$T/c" & C=$!
ok=1; wait $A || ok=0; wait $B || ok=0; wait $C || ok=0
[ $ok = 1 ] || { tail -n 20 "$T/a" "$T/b" "$T/c"; echo "Not published."; exit 1; }
COPYFILE_DISABLE=1 tar -C site --exclude .DS_Store -czf "$T/site.tar.gz" .
gh release view live -R $R > /dev/null 2>&1 || gh release create live -R $R --title "The site that is online" --notes "Uploaded by scripts/publish.sh"
gh release upload live "$T/site.tar.gz" -R $R --clobber
gh workflow run publish.yml -R $R
echo "Sent. It is online in a few minutes."
