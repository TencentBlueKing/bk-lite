#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")"

NATS_BOX=bk-lite.tencentcloudcr.com/bklite/natsio/nats-box
MAX_WAIT=60
MAX_SYNC_WAIT=300
RETRY_INTERVAL=2
PROBE_TRIES=8

err() { printf 'Proxy: %s\n' "$1" >&2; exit 1; }

[ -r .env ] || err ".env not found"
command -v jq >/dev/null 2>&1 || err "jq is required"
docker compose version >/dev/null 2>&1 || err "Docker Compose is required"

# 只从 compose 解析结果读配置，不执行 .env。
load_compose_env() {
    local dir=$1 config urls rest
    config=$(docker compose --project-directory "$dir" config --format json 2>/dev/null) ||
        err "Compose configuration is invalid"
    urls=$(jq -er '.services["nats-executor"].environment.NATS_URLS' <<< "$config") ||
        err "Cannot read NATS admin URL from compose config"
    rest=${urls#*://}
    NATS_ADMIN_USERNAME=${rest%%:*}
    rest=${rest#*:}
    NATS_ADMIN_PASSWORD=${rest%@nats:4222}
    NATS_IMAGE=$(jq -er '.services.nats.image' <<< "$config")
    COLLECTOR_IMAGE=$(jq -er '.services["fusion-collector"].image' <<< "$config")
    HTTPS_PORT=$(jq -er '.services.traefik.ports[0].published' <<< "$config") ||
        err "Cannot determine the Proxy HTTPS entry point"
}

MIRROR=conf/nats/jetstream.json
STREAM=$(jq -er '.name' "$MIRROR")
SOURCE_API=$(jq -er '.mirror.external.api' "$MIRROR")

# 账号密码只进容器环境，不出现在 docker 参数里。
nats_request() {
    local network=$1 cert_dir=$2 server=$3 subject=$4 payload=${5:-}
    NATS_USER="$NATS_ADMIN_USERNAME" NATS_PASSWORD="$NATS_ADMIN_PASSWORD" \
        docker run --rm --network "$network" -e NATS_USER -e NATS_PASSWORD \
        -v "$cert_dir/conf/certs/ca.crt:/tmp/nats/ca.crt:ro" "$NATS_BOX" \
        nats --no-context --server "tls://$server:4222" --tlsca /tmp/nats/ca.crt --timeout 3s \
        request --raw "$subject" ${payload:+"$payload"} 2>/dev/null
}

stream_missing() { jq -e '.error.err_code == 10059' >/dev/null <<< "$1"; }

stream_ready() {
    jq -e '(.config.name != null) or (.error.err_code == 10059)' >/dev/null <<< "$1"
}

check_mirror() {
    jq -e --arg api "$SOURCE_API" --arg stream "$STREAM" '
        .config.mirror.name == $stream and .config.mirror.external.api == $api
    ' >/dev/null <<< "$1" || err "Existing $STREAM has a different mirror source. Review migration before upgrading."
}

probe_source() {
    local candidate="" source="" attempt probe_config domain
    probe_config=$(mktemp "$PWD/conf/nats/.probe.XXXXXX")
    domain="proxy-preflight-$$"
    sed "s/domain: leaf-.*/domain: $domain/" conf/nats/nats.conf > "$probe_config"
    docker run --rm --network none \
        -v "$PWD/conf/nats/nats.conf:/etc/nats/nats.conf:ro" \
        -v "$PWD/conf/certs:/etc/nats/certs:ro" \
        "$NATS_IMAGE" -t -c /etc/nats/nats.conf >/dev/null 2>&1 || {
        rm -f "$probe_config"
        err "Candidate NATS configuration failed validation"
    }
    candidate=$(docker run -d --tmpfs /nats \
        -v "$probe_config:/etc/nats/nats.conf:ro" \
        -v "$PWD/conf/certs:/etc/nats/certs:ro" \
        "$NATS_IMAGE" -c /etc/nats/nats.conf 2>/dev/null) || {
        rm -f "$probe_config"
        err "Cannot start the temporary NATS check"
    }
    for attempt in $(seq 1 "$PROBE_TRIES"); do
        if source=$(nats_request "container:$candidate" "$PWD" 127.0.0.1 "$SOURCE_API.STREAM.INFO.$STREAM") &&
            stream_ready "$source"; then
            break
        fi
        source=""
        sleep "$RETRY_INTERVAL"
    done
    docker rm -f "$candidate" >/dev/null 2>&1 || true
    rm -f "$probe_config"
    [ -n "$source" ] || err "Cannot reach the source JetStream domain. Check the Leafnode endpoint, TLS, credentials and domain."
    printf '%s\n' "$source"
}

inspect_live_mirror() {
    local live=$1 existing installed_stream=$STREAM
    if [ -r "$live/conf/nats/jetstream.json" ]; then
        installed_stream=$(jq -er '.name' "$live/conf/nats/jetstream.json")
    fi
    load_compose_env "$live"
    existing=$(nats_request bklite-proxy "$live" nats "\$JS.API.STREAM.INFO.$installed_stream") ||
        err "Cannot inspect the installed Proxy mirror. Check the running Proxy before upgrading."
    if ! stream_missing "$existing"; then
        jq -e '.config.name != null' >/dev/null <<< "$existing" || err "Existing stream lookup returned an error"
        check_mirror "$existing"
    fi
}

preflight() {
    local live=$1 source
    load_compose_env "$PWD"
    source=$(probe_source) || exit 1
    if [ ! -f "$live/docker-compose.yaml" ]; then
        return 0
    fi
    stream_missing "$source" && err "The source stream $STREAM is missing. Restore it before upgrading."
    inspect_live_mirror "$live"
}

copy_binaries() {
    mkdir -p bin
    docker run --rm --network none \
        -v "$PWD/bin:/tmp/bin" --entrypoint=/bin/bash "$COLLECTOR_IMAGE" \
        -c 'set -euo pipefail
            required=$(du -sk bin | awk "{ print \$1 }")
            available=$(df -Pk /tmp/bin | awk "NR == 2 { print \$4 }")
            if [ "$available" -lt $((required + 65536)) ]; then
                echo "Insufficient free space to copy Proxy collector binaries" >&2
                exit 1
            fi
            cp -ar bin/. /tmp/bin/' || err "Failed to copy binaries"
}

wait_source() {
    local source="" attempt
    for attempt in $(seq 1 "$PROBE_TRIES"); do
        if source=$(nats_request bklite-proxy "$PWD" nats "$SOURCE_API.STREAM.INFO.$STREAM") &&
            stream_ready "$source"; then
            printf '%s\n' "$source"
            return 0
        fi
        sleep "$RETRY_INTERVAL"
    done
    err "Source JetStream domain is unreachable"
}

sync_mirror() {
    local existing elapsed=0 state
    existing=$(nats_request bklite-proxy "$PWD" nats "\$JS.API.STREAM.INFO.$STREAM") ||
        err "Cannot inspect the local mirror"
    if stream_missing "$existing"; then
        existing=$(nats_request bklite-proxy "$PWD" nats "\$JS.API.STREAM.CREATE.$STREAM" "$(cat "$MIRROR")") ||
            err "Cannot create the local mirror"
        jq -e '.config.name != null' >/dev/null <<< "$existing" || err "JetStream rejected mirror creation"
    else
        check_mirror "$existing"
    fi
    while true; do
        if state=$(nats_request bklite-proxy "$PWD" nats "\$JS.API.STREAM.INFO.$STREAM") &&
            jq -e '.mirror.lag == 0 and .mirror.error == null' >/dev/null <<< "$state"; then
            return 0
        fi
        elapsed=$((elapsed + RETRY_INTERVAL))
        [ "$elapsed" -ge "$MAX_SYNC_WAIT" ] &&
            err "JetStream sync timeout (${MAX_SYNC_WAIT}s); check Leafnode address, credentials and source domain"
        sleep "$RETRY_INTERVAL"
    done
}

https_ready() {
    local status
    status=$(docker run --rm --network bklite-proxy --entrypoint curl \
        -v "$PWD/conf/certs/ca.crt:/tmp/nats/ca.crt:ro" "$NATS_BOX" \
        --noproxy '*' --silent --connect-timeout 2 --max-time 3 \
        --cacert /tmp/nats/ca.crt --output /dev/null --write-out '%{http_code}' \
        "https://traefik:$HTTPS_PORT/" 2>/dev/null) || return 1
    [[ "$status" =~ ^[23][0-9][0-9]$ ]]
}

services_ready() {
    local states
    states=$(docker compose ps --all --format json 2>/dev/null) || return 1
    jq -es '
        [ .[] | if type == "array" then .[] else . end ] as $rows |
        ($rows | length) > 0 and
        any($rows[]; .Service == "apm-regional-queue-init" and .State == "exited" and .ExitCode == 0) and
        all($rows[];
            if .Service == "apm-regional-queue-init" then true
            elif .Service == "redis" then .State == "running" and .Health == "healthy"
            else .State == "running" end)
    ' >/dev/null <<< "$states"
}

wait_ready() {
    local elapsed=0 consecutive=0
    while [ "$elapsed" -le "$MAX_WAIT" ]; do
        if services_ready && https_ready; then
            consecutive=$((consecutive + 1))
            [ "$consecutive" -ge 2 ] && return 0
        else
            consecutive=0
        fi
        sleep "$RETRY_INTERVAL"
        elapsed=$((elapsed + RETRY_INTERVAL))
    done
    err "Proxy services or HTTPS route did not stay ready"
}

if [ "${1:-}" = preflight ]; then
    [ -n "${2:-}" ] || err "preflight requires the live install path"
    preflight "$2"
    exit 0
fi

load_compose_env "$PWD"
copy_binaries
docker compose up -d --force-recreate || err "Failed to start"

source_info=$(wait_source)
if stream_missing "$source_info"; then
    printf 'Proxy started. Source stream %s is pending. Upload the first package and rerun the installer.\n' "$STREAM"
    exit 0
fi
sync_mirror
wait_ready
