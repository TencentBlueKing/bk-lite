#!/bin/bash
# 在目标 Linux 上按匹配规则采集进程指标，只依赖 bash 与 /proc，不依赖目标机解释器。
# 匹配规则由采集端翻译成 POSIX 扩展正则，经环境变量逐条传入：
#   BK_PROCESS_COLLECTOR、BK_PROCESS_COUNT、BK_PROCESS_RE_<i>、BK_PROCESS_NOCASE_<i>、BK_PROCESS_PROBE_<i>、BK_PROCESS_PORTS_<i>
# 逐进程循环里只用 bash 内建命令，避免每个进程起子进程拖慢扫描、污染 CPU 取样。
# 采集会话（本脚本及其 shell、sshd 会话进程）不计入匹配结果，sshd 监听进程保留。
# Ansible 会按 Jinja 模板渲染 raw 命令：脚本里不能出现左花括号紧跟 #、% 或另一个左花括号。
set +e
set +u
export LC_ALL=C
export LANG=C
export BK_PROCESS_COLLECTOR=1

count=${BK_PROCESS_COUNT:-0}
case "$count" in
  ''|*[!0-9]*) count=0 ;;
esac
if [ "$count" -le 0 ]; then
  echo '{"error":"invalid_payload"}'
  exit 0
fi

_ppid=0
_ticks=0
read_stat() {
  local line rest IFS=$' \t\n'
  { IFS= read -r line < "/proc/$1/stat"; } 2>/dev/null || return 1
  rest=${line##*) }
  set -- $rest
  [ $# -ge 13 ] || return 1
  _ppid=$2
  _ticks=$(( ${12} + ${13} ))
}

_cmd=""
read_cmdline() {
  local arg=""
  _cmd=""
  { { while IFS= read -r -d '' arg; do
        _cmd="$_cmd${_cmd:+ }$arg"
      done; } < "/proc/$1/cmdline"; } 2>/dev/null
  [ -n "$arg" ] && _cmd="$_cmd${_cmd:+ }$arg"
}

read_comm() {
  _comm=""
  { IFS= read -r _comm < "/proc/$1/comm"; } 2>/dev/null
}

is_collector_process() {
  local item
  [ -r "/proc/$1/environ" ] || return 1
  while IFS= read -r -d '' item; do
    [ "$item" = "BK_PROCESS_COLLECTOR=1" ] && return 0
  done < "/proc/$1/environ"
  return 1
}

is_sshd_listener() {
  read_comm "$1"
  case "$_comm" in sshd|sshd-session) ;; *) return 1 ;; esac
  read_cmdline "$1"
  case "$_cmd" in
    *'[listener]'*) return 0 ;;
    *'[priv]'*|*@*) return 1 ;;
  esac
  read_stat "$1" || return 0
  read_comm "$_ppid"
  case "$_comm" in sshd|sshd-session) return 1 ;; esac
  return 0
}

excluded=()
excluded[$$]=1
if read_stat "$$"; then
  pid=$_ppid
  guard=0
  while [ "$pid" -gt 1 ] && [ "$guard" -lt 64 ] && [ -z "${excluded[$pid]}" ]; do
    guard=$((guard + 1))
    is_sshd_listener "$pid" && break
    excluded[$pid]=1
    read_stat "$pid" || break
    pid=$_ppid
  done
fi

res=()
nocase=()
utf8=()
errs=()
matched=()
i=0
while [ "$i" -lt "$count" ]; do
  name="BK_PROCESS_RE_$i"
  res[$i]=${!name}
  name="BK_PROCESS_NOCASE_$i"
  nocase[$i]=${!name}
  name="BK_PROCESS_UTF8_$i"
  utf8[$i]=${!name}
  matched[$i]=""
  errs[$i]=""
  if [ -z "${res[$i]}" ]; then
    errs[$i]="missing_pattern"
  else
    re=${res[$i]}
    if [ "${utf8[$i]}" = "1" ]; then export LC_ALL=C.UTF-8 LANG=C.UTF-8; else export LC_ALL=C LANG=C; fi
    [[ "" =~ $re ]]
    [ $? -eq 2 ] && errs[$i]="invalid_pattern"
  fi
  i=$((i + 1))
done

union=()
union_count=0
in_union=()
for dir in /proc/[0-9]*; do
  pid=${dir#/proc/}
  [ -n "${excluded[$pid]}" ] && continue
  read_comm "$pid"
  [ -n "$_comm" ] || continue
  read_cmdline "$pid"
  # 其它并发采集会话的命令行里带着本次规则，不能算成目标进程。
  case "$_cmd" in *BK_PROCESS_COUNT=*) continue ;; esac
  # 内层 bash 和它拉起的 sleep/timeout 命令行里没有上述前缀，用导出标记排除。
  is_collector_process "$pid" && continue
  i=0
  while [ "$i" -lt "$count" ]; do
    if [ -z "${errs[$i]}" ]; then
      re=${res[$i]}
      if [ "${utf8[$i]}" = "1" ]; then export LC_ALL=C.UTF-8 LANG=C.UTF-8; else export LC_ALL=C LANG=C; fi
      [ "${nocase[$i]}" = "1" ] && shopt -s nocasematch
      hit=0
      # 与本机 Telegraf procstat 的 pattern 一致：只匹配命令行，空命令行也参与匹配。
      if [[ $_cmd =~ $re ]]; then
        hit=1
      fi
      shopt -u nocasematch
      if [ "$hit" = "1" ]; then
        matched[$i]="${matched[$i]} $pid"
        if [ -z "${in_union[$pid]}" ]; then
          in_union[$pid]=1
          union[$union_count]=$pid
          union_count=$((union_count + 1))
        fi
      fi
    fi
    i=$((i + 1))
  done
done

read_uptime_cs() {
  local up rest
  IFS=' ' read -r up rest < /proc/uptime
  up=${up/./}
  _cs=$((10#$up))
}

first=()
cpu_c=()
if [ "$union_count" -gt 0 ]; then
  read_uptime_cs
  started=$_cs
  for pid in "${union[@]}"; do
    read_stat "$pid" && first[$pid]=$_ticks
  done
  sleep 1
  read_uptime_cs
  elapsed=$((_cs - started))
  [ "$elapsed" -gt 0 ] || elapsed=1
  clk_tck=$(getconf CLK_TCK 2>/dev/null)
  case "$clk_tck" in ''|*[!0-9]*) clk_tck=100 ;; esac
  for pid in "${union[@]}"; do
    [ -n "${first[$pid]}" ] || continue
    read_stat "$pid" || continue
    delta=$((_ticks - first[$pid]))
    [ "$delta" -ge 0 ] || delta=0
    cpu_c[$pid]=$((delta * 1000000 / (clk_tck * elapsed)))
  done
fi

page_kb=4
page_size=$(getconf PAGESIZE 2>/dev/null)
case "$page_size" in ''|*[!0-9]*) ;; *) page_kb=$((page_size / 1024)) ;; esac
[ "$page_kb" -gt 0 ] || page_kb=4
mem_total_kb=0
while IFS=' ' read -r key value rest; do
  if [ "$key" = "MemTotal:" ]; then
    mem_total_kb=$value
    break
  fi
done < /proc/meminfo

probe_port() {
  local address=$1 port=$2
  if command -v timeout >/dev/null 2>&1; then
    timeout 3 bash -c "exec 3<>/dev/tcp/$address/$port" >/dev/null 2>&1 && return 0
    return 1
  fi
  ( exec 3<>"/dev/tcp/$address/$port" ) >/dev/null 2>&1 &
  local child=$! waited=0
  while kill -0 "$child" 2>/dev/null && [ "$waited" -lt 30 ]; do
    sleep 0.1
    waited=$((waited + 1))
  done
  if kill -0 "$child" 2>/dev/null; then
    kill "$child" 2>/dev/null
    wait "$child" 2>/dev/null
    return 1
  fi
  wait "$child"
}

format_fixed() {
  local value=$1 scale=$2 digits=$3 whole frac
  whole=$((value / scale))
  frac=$((value % scale))
  printf "%d.%0${digits}d" "$whole" "$frac"
}

probe_cache=" "
out=""
i=0
while [ "$i" -lt "$count" ]; do
  [ "$i" -gt 0 ] && out="$out,"
  if [ -n "${errs[$i]}" ]; then
    out="$out{\"lookup_ok\":false,\"error\":\"${errs[$i]}\"}"
    i=$((i + 1))
    continue
  fi
  alive=0
  cpu_sum=0
  rss_kb=0
  threads=0
  fds=0
  fd_complete=1
  for pid in ${matched[$i]}; do
    [ -d "/proc/$pid" ] || continue
    alive=$((alive + 1))
    cpu_sum=$((cpu_sum + ${cpu_c[$pid]:-0}))
    if { IFS=' ' read -r _size resident _rest < "/proc/$pid/statm"; } 2>/dev/null; then
      rss_kb=$((rss_kb + resident * page_kb))
    fi
    { { while IFS=$':\t ' read -r key value _rest; do
          if [ "$key" = "Threads" ]; then
            threads=$((threads + value))
            break
          fi
        done; } < "/proc/$pid/status"; } 2>/dev/null
    if [ -r "/proc/$pid/fd" ] && [ -x "/proc/$pid/fd" ]; then
      shopt -s nullglob
      set -- "/proc/$pid/fd/"*
      shopt -u nullglob
      fds=$((fds + $#))
    else
      fd_complete=0
    fi
  done
  mem_milli=0
  if [ "$mem_total_kb" -gt 0 ]; then
    mem_milli=$((rss_kb * 1000000 / mem_total_kb))
  fi
  item="{\"lookup_ok\":true,\"matched_count\":$alive"
  item="$item,\"cpu_usage\":$(format_fixed "$cpu_sum" 100 2)"
  item="$item,\"memory_usage\":$(format_fixed "$mem_milli" 10000 4)"
  item="$item,\"memory_rss\":$((rss_kb * 1024)),\"num_threads\":$threads"
  if [ "$alive" -gt 0 ] && [ "$fd_complete" = "1" ]; then
    item="$item,\"num_fds\":$fds"
  fi

  name="BK_PROCESS_PROBE_$i"
  address=${!name:-127.0.0.1}
  name="BK_PROCESS_PORTS_$i"
  ports_csv=${!name}
  port_json=""
  saved_ifs=$IFS
  IFS=','
  port_items=($ports_csv)
  IFS=$saved_ifs
  for port in "${port_items[@]}"; do
    case "$port" in ''|*[!0-9]*) continue ;; esac
    key="$address/$port"
    case "$probe_cache" in
      *" $key=0 "*) code=0 ;;
      *" $key=2 "*) code=2 ;;
      *)
        if probe_port "$address" "$port"; then code=0; else code=2; fi
        probe_cache="$probe_cache$key=$code "
        ;;
    esac
    [ -n "$port_json" ] && port_json="$port_json,"
    port_json="$port_json{\"port\":\"$port\",\"result_code\":$code}"
  done
  out="$out$item,\"ports\":[$port_json]}"
  i=$((i + 1))
done

printf '{"results":[%s]}\n' "$out"
