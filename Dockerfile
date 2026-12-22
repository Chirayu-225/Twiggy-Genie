# One image: the UI, the API and the MCP server on one port.
# No ARG for a key on purpose: Render offers every env var as a build argument, and an ARG would store it in the image.

# ---------- stage 1: the Next.js static export ----------
FROM node:22-slim AS ui
WORKDIR /ui
ENV NEXT_TELEMETRY_DISABLED=1
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: FastAPI ----------
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
# app/config.py looks for the UI at ../frontend/out
COPY --from=ui /ui/out /srv/frontend/out
RUN useradd --system --no-create-home genie
USER genie

ENV PORT=8000
EXPOSE 8000
# Migrations first: if they fail, the container stops and Render keeps the old version running.
# exec: uvicorn gets the stop signal, so a chat in progress can end. Forwarded headers come only from Render's proxy.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --proxy-headers --forwarded-allow-ips '*'"]
