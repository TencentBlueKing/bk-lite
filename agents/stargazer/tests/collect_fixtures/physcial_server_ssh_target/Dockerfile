FROM docker.m.daocloud.io/library/ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      openssh-server sudo iproute2 curl pciutils dmidecode \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /run/sshd

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && rm -f /etc/ssh/ssh_host_*

EXPOSE 22
CMD ["bash", "/entrypoint.sh"]
