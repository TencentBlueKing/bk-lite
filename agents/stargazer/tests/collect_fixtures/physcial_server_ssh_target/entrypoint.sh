#!/bin/bash
set -euo pipefail
secret=/run/secrets/ssh_password
if [[ ! -s "$secret" ]]; then
  echo '缺少临时 SSH 凭据' >&2
  exit 1
fi
password=$(cat "$secret")
[[ "$password" =~ ^[a-f0-9]{64}$ ]] || exit 1
printf 'root:%s\n' "$password" | chpasswd
unset password
ssh-keygen -A
echo "127.0.0.1 $(cat /etc/ssh/ssh_host_ed25519_key.pub)" >/run/qa_hosts
printf '#!/bin/sh\ncat /run/secrets/ssh_password\n' >/run/qa_askpass
chmod 700 /run/qa_askpass
# 隔离容器通常看不到 PCI 网卡。只在测试目录模拟设备，不挂载宿主机 sysfs。
if ! compgen -G '/sys/bus/pci/devices/*/net/*' >/dev/null; then
  mkdir -p /run/qa-pci/0000:00:03.0/net/eth0
  printf '#!/bin/sh\necho "00:03.0 Ethernet controller: QA Dummy NIC"\n' >/usr/local/sbin/lspci
  # 模拟物理机时，容器检测会让采集脚本提前退出。
  printf '#!/bin/sh\necho none\n' >/usr/local/sbin/systemd-detect-virt
  chmod 755 /usr/local/sbin/{lspci,systemd-detect-virt}
fi
exec /usr/sbin/sshd -D -o PermitRootLogin=yes -o PasswordAuthentication=yes
