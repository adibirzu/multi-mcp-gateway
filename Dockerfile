# Multi-MCP Gateway Dockerfile
# Build: docker build -t multi-mcp-gateway .
# Run: docker run -p 8080:8080 -e MCP_CONFIG_PATH=/config/servers.yaml -v ./config:/config multi-mcp-gateway

FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN useradd --create-home --shell /bin/bash appuser

# Set work directory
WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY mcp_http_gateway.py .
COPY server_config.py .
COPY server_connection.py .
COPY oauth_security.py .

# Copy optional modules (if they exist)
COPY oci_utilities.py* ./

# Create config directory
RUN mkdir -p /config && chown appuser:appuser /config

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 8080

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

# Default environment variables
ENV MCP_GATEWAY_HOST=0.0.0.0 \
    MCP_GATEWAY_PORT=8080 \
    MCP_OAUTH_ENABLED=false

# Run the gateway
CMD ["python", "mcp_http_gateway.py"]
