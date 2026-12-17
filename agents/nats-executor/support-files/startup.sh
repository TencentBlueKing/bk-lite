#!/bin/bash
set -euo pipefail
umask 077

# Optional SSH/SCP host key verification:
# set SSH_KNOWN_HOSTS_FILE to a mounted known_hosts file path.
# The Go process reads this environment variable directly; it is not written to config.yml.

trim_ws() {
    local v="$1"
    v="${v#"${v%%[![:space:]]*}"}"
    v="${v%"${v##*[![:space:]]}"}"
    printf '%s' "$v"
}

is_placeholder() {
    [[ "$1" == \$\{* || "$1" == \{\{* ]]
}

has_control_newline() {
    [[ "$1" == *$'\n'* || "$1" == *$'\r'* ]]
}

escape_yaml_dq() {
    local v="$1"
    v="${v//\\/\\\\}"
    v="${v//\"/\\\"}"
    printf '%s' "$v"
}

fail() {
    echo "nats-executor startup error: $1" >&2
    exit 1
}

nats_urls="$(trim_ws "${NATS_URLS:-}")"
if [ -z "$nats_urls" ] || is_placeholder "$nats_urls"; then
    fail "NATS_URLS is required and must be a resolved non-empty URL"
fi
if has_control_newline "$nats_urls"; then
    fail "NATS_URLS must not contain newline characters"
fi

nats_instance_id="$(trim_ws "${NATS_INSTANCE_ID:-}")"
if [ -z "$nats_instance_id" ] || is_placeholder "$nats_instance_id"; then
    fail "NATS_INSTANCE_ID is required and must be a resolved non-empty value"
fi
if has_control_newline "$nats_instance_id"; then
    fail "NATS_INSTANCE_ID must not contain newline characters"
fi

tls_enabled=false
nats_ca_file=""
if [[ "$nats_urls" == tls:* ]]; then
    tls_enabled=true
    nats_ca_file="$(trim_ws "${NATS_CA_FILE:-}")"
    if [ -z "$nats_ca_file" ] || is_placeholder "$nats_ca_file"; then
        fail "NATS_CA_FILE is required when NATS_URLS uses tls:"
    fi
    if has_control_newline "$nats_ca_file"; then
        fail "NATS_CA_FILE must not contain newline characters"
    fi
    if [ ! -f "$nats_ca_file" ] || [ ! -r "$nats_ca_file" ]; then
        fail "NATS_CA_FILE must point to a readable regular file: $nats_ca_file"
    fi
fi

config_file="${NATS_EXECUTOR_CONFIG_FILE:-/opt/config.yml}"
if [ -L "$config_file" ]; then
    fail "config file path must not be a symlink: $config_file"
fi
if [ -e "$config_file" ] && [ ! -f "$config_file" ]; then
    fail "config file path exists and is not a regular file: $config_file"
fi

config_dir="$(dirname "$config_file")"
mkdir -p "$config_dir"
tmp_file="$(mktemp "$config_dir/.config.yml.XXXXXX")"
trap 'rm -f "${tmp_file:-}"' EXIT
chmod 0600 "$tmp_file"

escaped_urls="$(escape_yaml_dq "$nats_urls")"
escaped_instance_id="$(escape_yaml_dq "$nats_instance_id")"

if [ "$tls_enabled" = true ]; then
    escaped_ca_file="$(escape_yaml_dq "$nats_ca_file")"
    cat > "$tmp_file" <<EOF
nats_urls: "${escaped_urls}"
nats_instanceId: "${escaped_instance_id}"

tls_enabled: "true"
tls_skip_verify: "false"
tls_ca_file: "${escaped_ca_file}"
EOF
else
    cat > "$tmp_file" <<EOF
nats_urls: "${escaped_urls}"
nats_instanceId: "${escaped_instance_id}"
EOF
fi

if mv -f "$tmp_file" "$config_file" 2>/dev/null; then
    chmod 0600 "$config_file"
else
    chmod 0600 "$config_file"
    cat "$tmp_file" > "$config_file"
    rm -f "$tmp_file"
fi
trap - EXIT

exec supervisord -n
