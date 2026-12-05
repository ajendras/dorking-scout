FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy only files required for runtime
COPY pyproject.toml .
COPY src/ ./src/
COPY templates/ ./templates/

# Install the package (console script "dork-scout" becomes available)
RUN pip install --no-cache-dir .

# Create directories for persistent storage and optional user config
RUN mkdir -p /data /config

# Sensible defaults for containerized runs (overridable via docker-compose)
ENV DORKSCOUT_DB_PATH=/data/dorkscout.db \
    DORKS_JSON_PATH=/config/dorks.json \
    NOISE_BLOCKLIST_PATH=/config/noise_domains.txt \
    PYTHONUNBUFFERED=1

EXPOSE 8000

# Starts the FastAPI app (with automatic AlertScheduler) via the CLI entrypoint.
# The "serve" subcommand ensures the web UI, API, scheduler and per-engine cache
# are all initialized exactly as in a normal deployment.
CMD ["dork-scout", "serve", "--host", "0.0.0.0", "--port", "8000"]
