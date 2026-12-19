# syntax=docker/dockerfile:1
# Targets linux/arm64 natively on both Apple Silicon Macs and 64-bit Raspberry Pi Zero 2 W.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Stockholm

WORKDIR /app

ARG INSTALL_PI_DEPS=true
COPY requirements.txt requirements-pi.txt ./

RUN apt-get update && apt-get install -y --no-install-recommends \
      fonts-dejavu-core \
      tzdata \
    && pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_PI_DEPS" = "true" ]; then \
         apt-get install -y --no-install-recommends gcc libc6-dev make swig \
         && python3 -c "import tarfile, urllib.request; tarfile.open(fileobj=urllib.request.urlopen('https://github.com/joan2937/lg/archive/refs/tags/v0.2.2.tar.gz'), mode='r|gz').extractall('/tmp')" \
         && make -C /tmp/lg-0.2.2 install \
         && ldconfig \
         && pip install --no-cache-dir -r requirements-pi.txt \
         && rm -rf /tmp/lg-0.2.2 \
         && apt-get purge -y --auto-remove gcc libc6-dev make swig; \
       fi \
    && rm -rf /var/lib/apt/lists/*

# Copy application code plus default config, plugins & local hub registry (volume-mountable at runtime)
COPY app/ ./app/
COPY config/ ./config/
COPY plugins/ ./plugins/
COPY hub_registry/ ./hub_registry/

RUN mkdir -p /app/data

EXPOSE 8080

# Single Uvicorn worker keeps RAM footprint well under 150 MB on 512 MB Pi Zero 2 W
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
