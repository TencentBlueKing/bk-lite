FROM ubuntu:24.04

RUN sed -i "s@http://.*.ubuntu.com@http://repo.huaweicloud.com@g"  /etc/apt/sources.list.d/ubuntu.sources 
ENV NATS_INSTANCE_ID "default"
ENV NATS_URLS ""
ENV SSH_KNOWN_HOSTS_FILE ""

RUN apt-get update && \
    apt-get install -y  sshpass supervisor&& \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

ADD ./nats-executor /opt/nats-executor
ADD ./support-files/startup.sh /opt/startup.sh
ADD ./support-files/service.conf /etc/supervisor/conf.d/service.conf

RUN chown root:root /opt /opt/startup.sh /opt/nats-executor /etc/supervisor/conf.d/service.conf && \
    chmod 0755 /opt /opt/startup.sh /opt/nats-executor && \
    chmod 0644 /etc/supervisor/conf.d/service.conf

ENTRYPOINT [ "/bin/bash", "/opt/startup.sh" ]
