FROM debian:bookworm-slim

ARG BUILD_ARCH
ARG BUILD_VERSION=0.4.0

ENV LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates curl python3 python3-libtorrent python3-pip python3-venv tini \
    && python3 -m venv --system-site-packages /opt/venv \
    && rm -rf /var/lib/apt/lists/*

COPY rootfs/app/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY rootfs/ /
COPY run.sh /run.sh
RUN chmod 0755 /run.sh \
    && mkdir -p /data/torrents /data/state

LABEL io.hass.name="tGateway" \
      io.hass.description="tGateway provides local libtorrent-to-HTTP streaming with an AIOStreams adapter" \
      io.hass.arch="${BUILD_ARCH}" \
      io.hass.type="addon" \
      io.hass.version="${BUILD_VERSION}"

EXPOSE 8099
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl --fail --silent http://127.0.0.1:8099/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/run.sh"]
