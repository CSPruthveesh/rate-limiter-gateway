FROM python:3.11-slim

WORKDIR /app

# Install system build dependencies for C/Postgres drivers
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies globally
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Ensure app root and site-packages are in PYTHONPATH & PATH
ENV PYTHONPATH="/app:/root/.local/lib/python3.11/site-packages:${PYTHONPATH}" \
    PATH="/root/.local/bin:/usr/local/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000 \
    WORKERS=4

# Copy application source code, Lua scripts, config, and scripts
COPY src ./src
COPY config ./config
COPY scripts ./scripts
COPY pyproject.toml .


EXPOSE 8000

# Container Health Check
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')" || exit 1

# Launch production multi-worker Uvicorn ASGI server
CMD ["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
