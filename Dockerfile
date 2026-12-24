# ---- Stage 1: build the React + TypeScript + Tailwind v4 frontend
FROM node:22-alpine AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: Python runtime serving API + SPA on one port
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY backend/ ./backend/
COPY --from=web /app/frontend/dist ./frontend/dist
# Run as an unprivileged user. /app/data holds the SQLite file (development) and the one-time admin password file.
RUN useradd --system --uid 10001 --home /app sutra && mkdir -p /app/data && chown -R sutra /app/data
USER sutra
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
