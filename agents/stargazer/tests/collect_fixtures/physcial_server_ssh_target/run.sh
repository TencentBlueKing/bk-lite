#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
compose=(docker compose)
if command -v docker-compose >/dev/null; then compose=(docker-compose); fi
export COMPOSE_PROJECT_NAME="qa-ssh-$(openssl rand -hex 6)"
export COMPOSE_FILE="$PWD/docker-compose.yaml"
case ${1:-} in
  --host) export COMPOSE_FILE="$COMPOSE_FILE:$PWD/host.yaml" ;;
  '') ;;
  *) echo '用法：bash run.sh [--host]' >&2; exit 2 ;;
esac
docker build -t physcial-server-ssh-target:qa .
dir=$(mktemp -d "$HOME/.bklite-ssh.XXXXXXXX")
export QA_SECRET_FILE="$dir/password"
cleanup() {
  "${compose[@]}" down --volumes || { rm -rf "$dir"; exit 1; }
  rm -rf "$dir"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
openssl rand -hex 32 >"$QA_SECRET_FILE"
"${compose[@]}" up --no-build --wait --wait-timeout 60
if [[ ${1:-} == --host ]]; then
  echo "仅本机 127.0.0.1:12226，root 临时凭据文件 ${QA_SECRET_FILE}。按回车清理。"
  read -r _
else
  script="$PWD/run_twice_collect.py"
  cd ../../../../../server
  export MINIO_ACCESS_KEY=qa MINIO_SECRET_KEY="$(openssl rand -hex 16)"
  if [[ -n ${QA_PYTHON:-} ]]; then "$QA_PYTHON" "$script"; else uv run python "$script"; fi
fi
