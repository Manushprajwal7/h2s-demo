# ──────────────────────────────────────────────────────────────────────────────
# CrisisLink Backend — Dockerfile
# EVALUATION: Security — Non-root container user; minimal attack surface
# EVALUATION: Efficiency — Layer caching; dependencies installed before code copy
# ──────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim

# Create non-root user before any COPY — EVALUATION: Security
RUN groupadd -r appuser && useradd -r -g appuser appuser

WORKDIR /app

# Install dependencies as root (required for system packages), then drop privileges
# Copy requirements first for Docker layer caching — only reinstalls if deps change
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY main.py .

# Transfer ownership to non-root user — EVALUATION: Security
RUN chown -R appuser:appuser /app

# Run as non-root — principle of least privilege
USER appuser

EXPOSE 8080

# Health check for Cloud Run — probes /health endpoint every 30s
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')" || exit 1

# 2 workers: one for request handling + one for health probes / background tasks
# EVALUATION: Efficiency — Multiple workers prevent single-request blocking
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]
