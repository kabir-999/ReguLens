# syntax=docker/dockerfile:1.7
# ReguLens API / worker image. Same image, different command.
FROM python:3.12-slim-bookworm AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# CPU-only torch keeps the image a few GB smaller; use a GPU base image if you need CUDA.
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.4,<3"
# Install dependencies from pyproject.toml alone, so code changes do not reinstall them.
# The runtime stage runs the application from /app/app (copied below), not from this install.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install ".[ml]" && pip uninstall -y regulens-backend

FROM python:3.12-slim-bookworm AS runtime
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin libgomp1 curl \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 regulens \
 && useradd --system --uid 10001 --gid regulens --home-dir /app --shell /usr/sbin/nologin regulens
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HF_HOME=/models/huggingface \
    ENVIRONMENT=production LOG_JSON=true
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY --chown=regulens:regulens app ./app
COPY --chown=regulens:regulens migrations ./migrations
COPY --chown=regulens:regulens alembic.ini ./
RUN mkdir -p /app/storage /models/huggingface && chown -R regulens:regulens /app/storage /models
USER regulens
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD curl -fsS -H "Host: api" http://127.0.0.1:8000/api/health || exit 1
# --forwarded-allow-ips is set by compose to the reverse proxy's fixed address only.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${API_WORKERS:-2} --proxy-headers --forwarded-allow-ips ${FORWARDED_ALLOW_IPS:-127.0.0.1} --no-server-header"]
