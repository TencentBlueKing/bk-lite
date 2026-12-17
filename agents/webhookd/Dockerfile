FROM python:3.12-trixie

# CVE-2026-111497：更新系统解码库；软件源未提供补丁时禁止生成发行镜像。
RUN apt-get update && \
    apt-get install -y --no-install-recommends libbrotli1 && \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libbrotli1)" ge '1.1.0-2+deb13u1' && \
    rm -rf /var/lib/apt/lists/*

ARG NEXUS_PYTHON_REPOSITY
RUN if [ -n "$NEXUS_PYTHON_REPOSITY" ]; then \
    pip3 config set global.index-url "$NEXUS_PYTHON_REPOSITY" && \
    pip3 config set global.trusted-host "$(echo $NEXUS_PYTHON_REPOSITY | sed -E 's|^https?://([^/:]+).*|\1|')"; \
    fi

RUN sed -i 's/deb.debian.org/repo.huaweicloud.com/g' /etc/apt/sources.list.d/debian.sources
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y vim  unzip wget curl pkg-config libssl-dev supervisor gettext-base jq && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Fail the build if the installed Brotli packages do not meet the repair baseline.
RUN set -eu; \
    . /etc/os-release; \
    test "$ID" = "debian"; \
    case "$VERSION_ID" in \
        12) required='1.0.9-2+deb12u1' ;; \
        13) required='1.1.0-2+deb13u1' ;; \
        *) echo "Unsupported Debian version for Brotli baseline: $VERSION_ID"; exit 1 ;; \
    esac; \
    for pkg in libbrotli1 libbrotli-dev; do \
        version="$(dpkg-query -W -f='${Version}' "$pkg")"; \
        echo "$pkg=$version; required >= $required"; \
        dpkg --compare-versions "$version" ge "$required"; \
    done

RUN curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl" && \
    chmod +x kubectl && mv kubectl /usr/local/bin/

ADD ./bin/webhookd /usr/local/bin/webhookd
ADD ./bin/runc /usr/local/bin/runc
ADD ./bin/mc /usr/local/bin/mc
ADD ./bin/docker-proxy /usr/local/bin/docker-proxy
ADD ./bin/docker-init /usr/local/bin/docker-init
ADD ./bin/dockerd /usr/local/bin/dockerd
ADD ./bin/docker-compose /usr/local/bin/docker-compose
ADD ./bin/docker /usr/local/bin/docker
ADD ./bin/ctr /usr/local/bin/ctr
ADD ./bin/containerd-shim-runc-v2 /usr/local/bin/containerd-shim-runc-v2
ADD ./bin/containerd /usr/local/bin/containerd

WORKDIR /apps/scripts
ADD ./compose /apps/scripts/compose
ADD ./kubernetes /apps/scripts/kubernetes
ADD ./common.sh /apps/scripts/common.sh
ADD ./infra /apps/scripts/infra
ADD ./*.yaml /apps/scripts/
ADD ./mlops /apps/scripts/mlops

RUN set -eu; \
    chown root:root \
        /usr/local/bin/kubectl \
        /usr/local/bin/webhookd \
        /usr/local/bin/runc \
        /usr/local/bin/mc \
        /usr/local/bin/docker-proxy \
        /usr/local/bin/docker-init \
        /usr/local/bin/dockerd \
        /usr/local/bin/docker-compose \
        /usr/local/bin/docker \
        /usr/local/bin/ctr \
        /usr/local/bin/containerd-shim-runc-v2 \
        /usr/local/bin/containerd; \
    chmod 0755 \
        /usr/local/bin/kubectl \
        /usr/local/bin/webhookd \
        /usr/local/bin/runc \
        /usr/local/bin/mc \
        /usr/local/bin/docker-proxy \
        /usr/local/bin/docker-init \
        /usr/local/bin/dockerd \
        /usr/local/bin/docker-compose \
        /usr/local/bin/docker \
        /usr/local/bin/ctr \
        /usr/local/bin/containerd-shim-runc-v2 \
        /usr/local/bin/containerd; \
    chown -R root:root /apps; \
    find /apps -type d -exec chmod 0755 {} +; \
    find /apps/scripts -type f -exec chmod 0644 {} +; \
    find /apps/scripts -type f \( -name '*.sh' -o -name '*.py' \) -exec chmod 0755 {} +; \
    install -d -o root -g root -m 0750 /opt/webhookd/compose
CMD ["/usr/local/bin/webhookd", "-hook-default-mode","buffered","-hook-scripts","/apps/scripts","-hook-timeout", "30"]
