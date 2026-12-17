# Stage 1: Build React + TypeScript + Vite SPA
FROM node:22-alpine AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI + SQLite WAL runtime
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r ./backend/requirements.txt

COPY backend/ ./backend/
# Copy compiled SPA bundle from stage 1 into backend/static
COPY --from=frontend-builder /build/backend/static ./backend/static

# Run as uid 1000 (matches omm user on OMM Server) so /app/data SQLite WAL files stay owned by omm
RUN mkdir -p /app/data && chown -R 1000:1000 /app
USER 1000:1000

ENV PYTHONPATH=/app/backend \
    HOST=127.0.0.1 \
    PORT=18003 \
    TZ=Asia/Shanghai \
    SICR_BASE_PATH=/sicr \
    SICR_DATA_DIR=/app/data \
    SICR_DB_PATH=/app/data/sicr.db \
    SICR_AUTH_MODE=header \
    SICR_BOOTSTRAP_ADMINS=feng.feng@philips.com,yufeng.zhu@philips.com

EXPOSE 18003

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18003/health', timeout=3)" || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host ${HOST} --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='127.0.0.1'"]
