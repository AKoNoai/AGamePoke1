FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy requirements first for layer caching
COPY patch_admin/backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Reuse shared single-source-of-truth PMAC crypto modules
COPY tools/pmac_crypto.py tools/pmac_tool.py /app/pmac_tools/

# Copy FastAPI application
COPY patch_admin/backend/app /app/app

# Persistent volumes for keyring/config and deduplicated blobs
RUN mkdir -p /data /storage
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
