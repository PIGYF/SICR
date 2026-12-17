# SICR Management Platform — OMM Server Deployment Guide

- **Public URL**: `https://www.szsc.pgn.philips.com/sicr/`
- **Local Bind**: `127.0.0.1:18003` (`network_mode: host`)
- **OMM Homepage Category**: `Material Planner`
- **Authentication**: OMM Nginx `snippets/sso-auth.conf` (`SICR_AUTH_MODE=header`)
- **Initial Bootstrap Admins**: `feng.feng@philips.com`, `yufeng.zhu@philips.com`

---

## 1. Prepare Persistent Data & Runtime Env on OMM Server

```bash
sudo mkdir -p /data/projects/sicr/data /data/deploy/apps
```

Create `/data/deploy/apps/sicr.runtime.env`:

```ini
HOST=127.0.0.1
PORT=18003
SICR_BASE_PATH=/sicr
SICR_DATA_DIR=/app/data
SICR_DB_PATH=/app/data/sicr.db
SICR_AUTH_MODE=header
SICR_BOOTSTRAP_ADMINS=feng.feng@philips.com,yufeng.zhu@philips.com
SICR_LOGOUT_URL=/_auth/logout
```

## 2. Install Nginx Subpath Config

```bash
sudo cp deploy/nginx-sicr.conf /etc/nginx/apps.d/sicr.conf
sudo nginx -t && sudo systemctl reload nginx
```

## 3. Build & Launch Container

```bash
docker compose up -d --build
curl -fsS http://127.0.0.1:18003/health
curl -fsS https://www.szsc.pgn.philips.com/sicr/health
```

## 4. Register Under OMM Homepage `Material Planner`

Add the SICR card entry under the **Material Planner** section of the OMM portal homepage:

```json
{
  "name": "SICR Platform",
  "description": "Supplier Initiated Change Request tracking, EOL/LTB coverage & CR/APQP management",
  "url": "/sicr/",
  "category": "Material Planner"
}
```

## 5. Initial Data Load & User Role Setup

1. Sign in via Philips SSO as `feng.feng@philips.com` or `yufeng.zhu@philips.com` (automatically granted `Admin`).
2. Open **Data Import** → upload `SICR.xlsx` to seed open SICRs, EOL mappings, SZ LTB items, and `10_Function_Owner` rules.
3. Open **Admin → Users & Roles** to pre-provision colleagues by `@philips.com` email or upgrade first-time SSO users from default `Viewer` to their functional roles (`SICR Coordinator`, `MP`, `R&D`, `SQE`, `Procurement`, `Buyer`, `ECO`, `Service`, `Admin`) and configure owner-name aliases.

## 6. Daily SQLite WAL Backup (Recommended Cron)

SQLite runs in `WAL` mode. Always back up using SQLite's online `.backup` API rather than plain `cp`:

```bash
0 2 * * * sqlite3 /data/projects/sicr/data/sicr.db ".backup '/data/projects/sicr/data/backup_$(date +\%Y\%m\%d).db'" && find /data/projects/sicr/data -name 'backup_*.db' -mtime +30 -delete
```
