# SICR Management Platform

Enterprise web platform for Philips Suzhou **Supplier Initiated Change Request (SICR)** end-to-end management, deployed on **OMM Server** (`https://www.szsc.pgn.philips.com/sicr/`, port `18003`, `Material Planner` category).

## Architecture
- **Backend**: FastAPI + SQLAlchemy 2.0 + SQLite (WAL mode) + OpenPyXL (`backend/`)
- **Frontend**: React 19 + TypeScript + Vite SPA (`frontend/` → compiled into `backend/static/`)
- **Auth**: OMM Nginx Header SSO (`X-Forwarded-Email` / `X-Forwarded-Preferred-Username`) with bootstrap Admins (`feng.feng@philips.com`, `yufeng.zhu@philips.com`), auto-provisioned `Viewer` on first login, and in-app Admin Role & Alias Management.
- **Language Policy**: English UI throughout; full UTF-8 Chinese support in remarks, descriptions, search, and UTF-8 BOM CSV exports.

## Local Quick Start

```powershell
# 1. Backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 18003 --reload

# 2. Frontend dev server (optional, proxies /api -> 18003)
cd frontend && npm run dev

# 3. Backend tests
$env:PYTHONPATH = "backend"
.\.venv\Scripts\pytest.exe backend\tests -v
```

## OMM Production Deployment
See [`deploy/README-OMM.md`](./deploy/README-OMM.md).
