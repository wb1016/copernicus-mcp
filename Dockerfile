# Copernicus MCP Server
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# shapely ships manylinux wheels; no compiler needed
COPY pyproject.toml README.md ./
COPY copernicus_mcp ./copernicus_mcp

RUN pip install .

RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import copernicus_mcp"

# Default: stdio transport (for MCP clients).
# For HTTP: docker run ... copernicus-mcp --transport http --host 0.0.0.0 --port 8000
ENTRYPOINT ["copernicus-mcp"]
CMD []
