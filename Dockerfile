# IwaraTool web server (main.py --web) for a NAS or server: the interface in any browser.
#
#   docker build -t iwaratool .
#   docker run -d -p 8550:8550 -e IWARATOOL_WEB_PASSWORD=change-me \
#     -v ./data:/data -v ./downloads:/downloads iwaratool
#
# See docker-compose.yml and docs/install/web.md (PUID / PGID, reverse proxies, aria2).

FROM python:3.12-slim-bookworm

ARG VERSION=dev
LABEL org.opencontainers.image.title="IwaraTool" \
      org.opencontainers.image.description="Iwara browser and batch downloader — web server mode" \
      org.opencontainers.image.source="https://github.com/Moeary/IwaraTool" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}"

# ffmpeg: the compress / cover tools and the repair check; aria2: the optional aria2 downloader;
# tini reaps child processes (aria2, ffmpeg) and forwards stop signals; tzdata for TZ.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg aria2 tini tzdata ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY main.py ./
COPY app ./app
COPY docker/entrypoint.sh /usr/local/bin/iwaratool-entrypoint
RUN chmod 0755 /usr/local/bin/iwaratool-entrypoint \
 && find /app -name "__pycache__" -prune -exec rm -rf {} + \
 && python -m compileall -q /app/app \
 && mkdir -p /data /downloads

ENV PYTHONUNBUFFERED=1 \
    IWARATOOL_WEB=1 \
    IWARATOOL_WEB_HOST=0.0.0.0 \
    IWARATOOL_WEB_PORT=8550 \
    IWARATOOL_DATA_DIR=/data \
    IWARATOOL_DOWNLOAD_DIR=/downloads \
    PUID=1000 \
    PGID=1000 \
    UMASK=022

EXPOSE 8550
VOLUME ["/data", "/downloads"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('IWARATOOL_WEB_PORT', '8550'), timeout=4)"

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/iwaratool-entrypoint"]
CMD ["python", "/app/main.py", "--web"]
