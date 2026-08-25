# Reliable Agentic Commerce - application image.
# Used for both the local Docker profile (app + Redpanda + Postgres) and the
# public cloud deployment (single web service, SQLite or managed Postgres).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    PORT=8000

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Train the model at build time so the artifact matches the installed
# scikit-learn version (deterministic; ~50k synthetic rows, a few seconds).
RUN python ml/train_model.py --rows 50000 || echo "model train skipped"

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=25s --retries=3 \
  CMD curl -fsS "http://localhost:${PORT}/health" || exit 1

# Shell form so ${PORT} (set by Render/Railway/Fly) is expanded.
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
