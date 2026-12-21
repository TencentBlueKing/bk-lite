# 由 proxy.sh 拼在 INSTALL_PATH、ARCHIVE 之后。宿主机安装事务。
parent=$(dirname "$INSTALL_PATH")
name=$(basename "$INSTALL_PATH")
live=$INSTALL_PATH
txn="$parent/.$name.installing"
stage="$txn/stage"
previous="$txn/previous"
retained="$parent/.$name.rollback"
marker=.proxy-install
apply_mark=.proxy-apply
lock="$parent/.$name.install.lock"

err() { printf '%s\n' "$1" >&2; exit 1; }

need_cmds() {
    local cmd
    for cmd in jq flock docker tar base64 gzip; do
        command -v "$cmd" >/dev/null 2>&1 || err "缺少 ${cmd}"
    done
    docker compose version >/dev/null 2>&1 || err "需要 Docker Compose v2"
}

on_signal() {
    trap '' INT TERM
    exit "$1"
}

# 单行 KEY=value；引号必须在同一行闭合。失败只返回行号。
env_line_ok() {
    local line=$1 value
    [[ "$line" =~ ^[[:space:]]*$ ]] && return 0
    [[ "$line" =~ ^[[:space:]]*# ]] && return 0
    [[ "$line" =~ ^(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=(.*)$ ]] || return 1
    value=${BASH_REMATCH[2]}
    if [[ "$value" == \"* ]]; then
        [[ "$value" == *\" && ${#value} -ge 2 ]] || return 1
    elif [[ "$value" == \'* ]]; then
        [[ "$value" == *\' && ${#value} -ge 2 ]] || return 1
    fi
    return 0
}

env_key() {
    local line=$1
    line=${line#export }
    line=${line#export	}
    printf '%s\n' "${line%%=*}"
}

check_env_file() {
    local file=$1 lineno=0 line
    [ -f "$file" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        lineno=$((lineno + 1))
        env_line_ok "$line" || {
            printf '.env 第 %s 行无法合并，请迁入 override 后重试\n' "$lineno" >&2
            exit 1
        }
    done < "$file"
}

package_keys() {
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        env_line_ok "$line" || continue
        [[ "$line" =~ ^[[:space:]]*$ ]] && continue
        [[ "$line" =~ ^[[:space:]]*# ]] && continue
        env_key "$line"
    done < "$1"
}

merge_env() {
    local pkg=$1 old=$2 out=$3 keys line key
    keys=$(package_keys "$pkg")
    cat "$pkg" > "$out"
    [ -f "$old" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        env_line_ok "$line" || return 1
        [[ "$line" =~ ^[[:space:]]*$ ]] && continue
        [[ "$line" =~ ^[[:space:]]*# ]] && continue
        key=$(env_key "$line")
        printf '%s\n' "$keys" | grep -Fxq "$key" && continue
        printf '%s\n' "$line" >> "$out"
    done < "$old"
}

keep_4223() {
    local old_compose=$1 new_compose=$2
    [ -f "$old_compose" ] || return 0
    grep -Fq '"4223:4222"' "$old_compose" || return 0
    grep -Fq '"4222:4222"' "$new_compose" || return 0
    sed 's/"4222:4222"/"4223:4222"/' "$new_compose" > "$txn/compose.yaml"
    mv "$txn/compose.yaml" "$new_compose"
}

apply_perms() {
    chmod 700 "$stage"
    chmod 600 "$stage/.env" "$stage/conf/nats/nats.conf" \
        "$stage/conf/certs/proxy.key" "$stage/conf/traefik/certs/proxy.key"
    chmod 711 "$stage/conf/certs"
    chmod 644 "$stage/conf/certs/ca.crt" "$stage/conf/apm/regional.yaml"
}

check_space() {
    local used_kib=0 archive_bytes free_kib
    if [ -d "$live" ]; then
        used_kib=$(du -sk "$live" | awk '{ print $1 }')
    fi
    archive_bytes=$(printf '%s' "$ARCHIVE" | base64 -d | gzip -dc | wc -c | tr -d ' ')
    free_kib=$(df -Pk "$parent" | awk 'NR == 2 { print $4 }')
    if [ "$free_kib" -lt $((used_kib + (archive_bytes + 1023) / 1024 + 65536)) ]; then
        err "可用空间不足（含 64 MiB 预留）"
    fi
}

validate_live() {
    if [ -e "$live" ] || [ -L "$live" ]; then
        if [ -L "$live" ] || [ ! -d "$live" ]; then
            err "安装路径必须是普通目录"
        fi
        if [ -n "$(find "$live" -type l -print -quit)" ]; then
            err "安装目录含符号链接，请人工核查"
        fi
    fi
}

validate_rollback() {
    if [ -e "$retained" ] || [ -L "$retained" ]; then
        if [ -L "$retained" ] || [ ! -d "$retained/previous" ] || [ ! -f "$retained/$marker" ]; then
            err "无法识别的回滚目录: ${retained}"
        fi
    fi
}

# 回滚只看 stage / previous / apply 标记是否还在。
rollback() {
    if [ ! -f "$txn/$marker" ]; then
        return 0
    fi
    if [ -d "$previous" ] && [ ! -e "$live" ] && [ ! -L "$live" ]; then
        mv "$previous" "$live" || return 1
    fi
    if [ ! -e "$stage" ]; then
        if [ -d "$previous" ]; then
            [ -d "$live" ] || return 1
            mv "$live" "$stage" || return 1
            mv "$previous" "$live" || return 1
            if [ -f "$txn/$apply_mark" ]; then
                # 被中断的 recreate 会留下改名的临时容器，先按项目整体移除（保留数据卷）。
                (cd "$live" && docker compose down --remove-orphans && docker compose up -d --force-recreate) || return 1
            fi
        elif [ -d "$live" ]; then
            if [ -f "$txn/$apply_mark" ]; then
                (cd "$live" && docker compose down) || return 1
            fi
            mv "$live" "$stage" || return 1
        fi
    fi
    return 0
}

commit() {
    if [ -d "$previous" ]; then
        rm -rf "$retained" || return 1
        mkdir "$retained" || return 1
        mv "$previous" "$retained/previous" || return 1
        touch "$retained/$marker" || return 1
    fi
    rm -rf "$txn"
}

cleanup() {
    local result=$?
    trap '' INT TERM
    trap - EXIT
    if [ "$result" -ne 0 ]; then
        if ! rollback; then
            printf '回滚未完成，请核查 %s\n' "$txn" >&2
            exit "$result"
        fi
        rm -rf "$txn"
        exit "$result"
    fi
    commit || exit 1
}

need_cmds
mkdir -p "$parent"
exec 9>"$lock"
flock -n 9 || err "已有 Proxy 安装在进行"

if [ -e "$txn" ] || [ -L "$txn" ]; then
    err "发现未完成的安装事务 ${txn}，请人工核查后再试"
fi
validate_live
validate_rollback
check_space
if [ -f "$live/.env" ]; then
    check_env_file "$live/.env"
fi

trap 'rmdir "$stage" "$txn" 2>/dev/null || :' EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
mkdir "$txn"
mkdir "$stage"
touch "$txn/$marker"
trap cleanup EXIT

if [ -d "$live" ]; then
    cp -a "$live"/. "$stage"/
fi
printf '%s' "$ARCHIVE" | base64 -d | tar -xzf - -C "$stage"
unset ARCHIVE
check_env_file "$stage/.env"
if [ -f "$live/.env" ]; then
    merge_env "$stage/.env" "$live/.env" "$txn/merged.env" || err "合并 .env 失败"
    mv "$txn/merged.env" "$stage/.env"
fi
keep_4223 "$live/docker-compose.yaml" "$stage/docker-compose.yaml"
apply_perms
(cd "$stage" && bash ./bootstrap.sh preflight "$live")

if [ -d "$live" ]; then
    mv "$live" "$previous"
fi
mv "$stage" "$live"
touch "$txn/$apply_mark"
(cd "$live" && bash ./bootstrap.sh)
