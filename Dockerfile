# MarketPulse API + dashboard image.
# Build:  docker build -t marketpulse .
# Run:    docker run --rm -p 8000:8000 -v marketpulse-data:/data marketpulse
# Then open http://127.0.0.1:8000/ (dashboard) or /health.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MARKETPULSE_DB=/data/marketpulse.db

WORKDIR /app

# Install the package (runtime dependencies only, no dev extras).
# pyproject.toml is copied first so this layer stays cached while
# only source files change.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 marketpulse \
    && mkdir -p /data \
    && chown -R marketpulse:marketpulse /data /app

USER marketpulse

# Captured events live here; mount a volume so they survive the container.
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# The API is read-only and serves the dashboard at /; a missing database
# renders an empty state, so the container starts before any capture.
CMD ["marketpulse-api", "--db", "/data/marketpulse.db", "--host", "0.0.0.0", "--port", "8000"]
