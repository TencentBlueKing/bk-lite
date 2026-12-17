FROM python:3.12-trixie AS community

# CVE-2026-111497：更新系统解码库；软件源未提供补丁时禁止生成发行镜像。
RUN apt-get update && \
    apt-get install -y --no-install-recommends libbrotli1 && \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libbrotli1)" ge '1.1.0-2+deb13u1' && \
    rm -rf /var/lib/apt/lists/*

ARG NEXUS_PYTHON_REPOSITY

RUN sed -i 's/deb.debian.org/repo.huaweicloud.com/g' /etc/apt/sources.list.d/debian.sources

RUN apt-get update && \
    apt-get install -y vim  unzip curl pkg-config libssl-dev  supervisor && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Sanic 进程数：每进程独立 GIL，用于绕开单进程 CPU 天花板；可在运行时用 -e 覆盖
ENV SANIC_WORKERS=4

WORKDIR /app

ADD . .

ADD support-files/supervisor/service.conf /etc/supervisor/conf.d/service.conf
ADD support-files/supervisor/supervisord.conf /etc/supervisor/stargazer-supervisord.conf

RUN if [ -n "$NEXUS_PYTHON_REPOSITY" ]; then \
    pip3 config set global.index-url "$NEXUS_PYTHON_REPOSITY" && \
    pip3 config set global.trusted-host "$(echo $NEXUS_PYTHON_REPOSITY | sed -E 's|^https?://([^/:]+).*|\1|')"; \
    fi

RUN pip3 install -e ".[dev,aliyun,qcloud,huawei,vmware,openstack,qingyun,snmp]"

RUN apt-get reinstall -y supervisor && \
    groupadd --system --gid 10001 stargazer && \
    useradd --system --uid 10001 --gid 10001 --home-dir /var/lib/stargazer --shell /usr/sbin/nologin stargazer && \
    install -d -o stargazer -g stargazer -m 0750 /var/lib/stargazer && \
    chmod 0644 /etc/supervisor/conf.d/service.conf /etc/supervisor/stargazer-supervisord.conf

ENV HOME=/var/lib/stargazer \
    PYTHONDONTWRITEBYTECODE=1

USER stargazer

CMD ["supervisord", "-n", "-c", "/etc/supervisor/stargazer-supervisord.conf"]

# 社区版使用 --target community；企业版保持默认的最后一个构建阶段。
FROM community AS enterprise
USER root

# Enterprise 通过 named context 注入，主 context 中的同名目录由 .dockerignore 排除。
COPY --from=enterprise_src . ./enterprise

ARG ENTERPRISE_SHA
RUN test -n "$ENTERPRISE_SHA" && printf '%s\n' "$ENTERPRISE_SHA" > /app/enterprise/.source-git-sha
LABEL com.weops.stargazer.enterprise.revision="$ENTERPRISE_SHA"

USER stargazer

# 构建期即验证本次事故涉及的 Enterprise 插件入口，禁止坏镜像进入仓库。
RUN python3 -c "import enterprise.plugins.inputs.sangforhci.sangforhci_info; import enterprise.plugins.inputs.sangforscp.sangforscp_info"
