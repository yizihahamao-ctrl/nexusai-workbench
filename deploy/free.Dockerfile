FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.lock backend/
RUN pip install --no-cache-dir -r backend/requirements.lock
COPY backend/download_model.py backend/
RUN python backend/download_model.py
COPY backend/*.py backend/
COPY benchmarks/*.json benchmarks/
COPY --from=ui /ui/dist/ frontend/dist/
USER 10001:10001
EXPOSE 10000
CMD ["sh","-c","exec python -m uvicorn backend.main:app --host 0.0.0.0 --port \"${PORT:-10000}\" --no-access-log"]
