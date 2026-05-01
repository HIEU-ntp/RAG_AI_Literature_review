# Multi-stage build for production-ready RAG API

FROM python:3.11-slim as builder

WORKDIR /app

# Build into a dedicated virtualenv so the runtime can use a stable import path.
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt


FROM python:3.11-slim

WORKDIR /app

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Copy Python dependencies from builder
COPY --from=builder /opt/venv /opt/venv

# Set PATH to use installed packages
ENV PATH=/opt/venv/bin:$PATH
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Copy application code
COPY . .

# Create non-root user for security
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app

# Explicitly reinstall cloud-sql-python-connector in runtime venv (ensure it's present)
RUN /opt/venv/bin/pip install --no-cache-dir "cloud-sql-python-connector[pg8000]>=1.6.0"

# Ensure venv ownership for appuser
RUN chown -R appuser:appuser /opt/venv
USER appuser

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8080/health')"

# Expose port
EXPOSE 8080

# Run API server
CMD ["/opt/venv/bin/python", "-m", "uvicorn", "src.research_rag.api:app", "--host", "0.0.0.0", "--port", "8080"]
