FROM node:24-bookworm-slim AS opspilot-pi
WORKDIR /pi
COPY apps/opspilot/pi/package*.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY apps/opspilot/pi/extension ./extension
RUN node node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js --version

FROM ghcr.io/tencentblueking/bk-lite/server-base:latest

# CVE-2026-111497：更新系统解码库；软件源未提供补丁时禁止生成发行镜像。
RUN apt-get update && \
    apt-get install -y --no-install-recommends cabextract libbrotli1 fonts-wqy-microhei && \
    . /etc/os-release && \
    case "$ID:$VERSION_ID" in \
      debian:12) minimum='1.0.9-2+deb12u1' ;; \
      debian:13) minimum='1.1.0-2+deb13u1' ;; \
      *) echo "未验证的 Brotli 发行版：$ID:$VERSION_ID" >&2; exit 1 ;; \
    esac && \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libbrotli1)" ge "$minimum" && \
    rm -rf /var/lib/apt/lists/*

ARG NEXUS_PYTHON_REPOSITY

WORKDIR /apps

ADD ./support-files/release/supervisor/app.conf  /etc/supervisor/conf.d/app.conf
ADD ./support-files/release/supervisor/nats.conf  /etc/supervisor/conf.d/nats.conf
ADD ./support-files/release/supervisor/celery.conf  /etc/supervisor/conf.d/celery.conf
ADD ./support-files/release/supervisor/opspilot_im_long_connection.conf  /etc/supervisor/conf.d/opspilot_im_long_connection.conf
ADD ./support-files/release/supervisor/workflow_worker.conf  /etc/supervisor/conf.d/workflow_worker.conf
ADD ./support-files/release/supervisor/snmp_trap_bridge.conf  /etc/supervisor/conf.d/snmp_trap_bridge.conf

ADD . .
COPY --from=opspilot-pi /usr/local/bin/node /usr/local/bin/node
COPY --from=opspilot-pi /pi /apps/apps/opspilot/pi

RUN if [ -n "$NEXUS_PYTHON_REPOSITY" ]; then \
    pip3 config set global.index-url "$NEXUS_PYTHON_REPOSITY" && \
    pip3 config set global.trusted-host "$(echo $NEXUS_PYTHON_REPOSITY | sed -E 's|^https?://([^/:]+).*|\1|')"; \
    fi

RUN pip3 install -e ".[cmdb,dev,mlops,opspilot]"
RUN sh ./support-files/release/rebuild_pillow.sh
RUN sh ./support-files/release/rebuild_numpy.sh

# Prefetch tiktoken encodings at build time so runtime does not contact Azure.
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken_cache
RUN mkdir -p /opt/tiktoken_cache && python3 -c "import tiktoken; tiktoken.get_encoding('cl100k_base'); tiktoken.get_encoding('o200k_base')"

RUN chmod +x ./support-files/release/startup.sh

RUN apt-get reinstall -y supervisor

ENTRYPOINT ["/bin/bash", "/apps/support-files/release/startup.sh"]
