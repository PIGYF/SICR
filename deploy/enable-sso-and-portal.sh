#!/usr/bin/env bash
# Enable OMM unified SSO (szsc-auth) for /sicr/ and register SICR under "Material Planner" on /var/www/html/index.html.
# Run on OMM Server with root privileges:
#   sudo bash /data/projects/sicr/deploy/enable-sso-and-portal.sh
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Please run with sudo: sudo bash $0" >&2
  exit 1
fi

NGX_SRC="/data/projects/sicr/deploy/nginx-sicr.conf"
NGX_DST="/etc/nginx/apps.d/sicr.conf"
INDEX_HTML="/var/www/html/index.html"

if [[ ! -f "$NGX_SRC" ]]; then
  echo "Missing $NGX_SRC" >&2
  exit 1
fi

echo "[1/3] Installing Nginx SSO config -> $NGX_DST"
cp "$NGX_SRC" "$NGX_DST"
chmod 0644 "$NGX_DST"
nginx -t
systemctl reload nginx

echo "[2/3] Adding SICR link under Material Planner in $INDEX_HTML"
python3 - "$INDEX_HTML" <<'PY'
import sys
from pathlib import Path

p = Path(sys.argv[1])
html = p.read_text(encoding="utf-8")
link = '<a href="/sicr/">SICR Platform</a>'
if '/sicr/' in html:
    print("  -> /sicr/ link already exists in index.html, skipping.")
else:
    target = '<div class="menu"><a href="/mps/">MPS</a></div>'
    replacement = f'<div class="menu"><a href="/mps/">MPS</a>{link}</div>'
    if target not in html:
        raise SystemExit("Could not locate Material Planner menu anchor in /var/www/html/index.html")
    p.write_text(html.replace(target, replacement, 1), encoding="utf-8")
    print("  -> Added SICR Platform link under Material Planner.")
PY

echo "[3/3] Refreshing OMM SERVER_GUIDE.md"
/usr/local/bin/update-server-guide --note "sicr: 启用 Nginx SSO (snippets/sso-auth.conf) 并在首页 Material Planner 新增 /sicr/ 入口" >/dev/null 2>&1 || true

echo "Done! Verify:"
echo "  curl --noproxy '*' -ksS https://127.0.0.1/sicr/health -H 'Host: www.szsc.pgn.philips.com'"
echo "  curl --noproxy '*' -ksI https://127.0.0.1/sicr/ -H 'Host: www.szsc.pgn.philips.com' | head -n 5"
