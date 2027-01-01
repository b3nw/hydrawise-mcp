FROM python:3.12-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install uv

COPY pyproject.toml .
COPY server.py .

RUN uv pip install --system -e .

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD ["curl", "--fail", "--silent", "--show-error", "--output", "/dev/null", "--location", "--max-redirs", "0", "--connect-timeout", "2", "--max-time", "5", "http://127.0.0.1:8000/live"]

CMD ["python", "server.py"]
