FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.12.0 /uv /usr/local/bin/uv

ENV HEADLESS=true \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    PYTHONUNBUFFERED=1 \
    XDG_CACHE_HOME=/tmp/nzwa-cache \
    XDG_CONFIG_HOME=/tmp/nzwa-config

WORKDIR /opt/agent
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --no-cache
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && .venv/bin/playwright install --with-deps chromium \
    && chmod -R a+rX /opt/playwright \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
ENTRYPOINT ["/opt/agent/.venv/bin/nzwa"]
CMD ["--help"]
