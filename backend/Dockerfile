FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

# Pango, HarfBuzz and fonts are required by WeasyPrint (the fallback PDF engine); Tesseract reads scanned PDF pages (OCR).
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 \
        libffi8 libjpeg62-turbo shared-mime-info fonts-dejavu-core fonts-liberation \
        tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# Chromium renders the PDF reports; installed in a shared path readable by the unprivileged user
RUN pip install -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && chmod -R a+rX /opt/ms-playwright \
    && rm -rf /var/lib/apt/lists/*

COPY alembic.ini docker-entrypoint.sh ./
COPY alembic ./alembic
COPY app ./app
RUN chmod +x docker-entrypoint.sh \
    && useradd --system --uid 10001 --home-dir /app bvd \
    && mkdir -p /data/storage && chown -R bvd /data

USER bvd
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=6s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=5)"
ENTRYPOINT ["./docker-entrypoint.sh"]
# Trust forwarded headers only from the compose network (nginx → backend). Do not use "*".
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"]
