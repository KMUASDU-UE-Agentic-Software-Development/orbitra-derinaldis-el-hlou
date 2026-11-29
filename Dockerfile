# Orbitra Ops Copilot — HTTP API (orbitra.agent.api:app).
#
#   docker build -t orbitra-api .
#   docker run --rm -p 127.0.0.1:8000:8000 -e ORBITRA_API_KEYS="alice:<sha256 hex>" orbitra-api
#
# ORBITRA_API_KEYS is required at startup (the container exits non-zero without it).
# LLM settings are only needed by POST /ask; pass them with -e or --env-file, never bake them in.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RETRIEVAL_BACKEND=memory

WORKDIR /app

# Dependencies first so the layer is cached while only the code changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Code and the data it reads (docs/ is the retrieval corpus). Owned by root: read-only for the app user.
COPY orbitra/ orbitra/
COPY docs/ docs/
COPY data/incidents.sample.json data/

RUN useradd --uid 10001 --no-create-home app
USER app

EXPOSE 8000

# slim has no curl: probe /health with the standard library.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"]

CMD ["uvicorn", "orbitra.agent.api:app", "--host", "0.0.0.0", "--port", "8000"]
