#!/bin/bash
# 在目标 Linux 上按匹配规则采集进程指标，并在目标机本机做 TCP 端口探测。
# 匹配规则和探测地址由采集器以 Base64 传入，避免把用户输入直接拼进命令行。
set -u

decode_b64() {
  printf '%s' "$1" | base64 -d 2>/dev/null || true
}

pattern=$(decode_b64 "${BK_PROCESS_PATTERN_B64:-}")
probe_address=$(decode_b64 "${BK_PROCESS_PROBE_B64:-}")
ports_csv="${BK_PROCESS_PORTS:-}"
if [ -z "$probe_address" ]; then
  probe_address="127.0.0.1"
fi

if [ -z "$pattern" ]; then
  echo '{"lookup_ok":false,"error":"missing_pattern"}'
  exit 0
fi
[[ "bk-lite-process-pattern" =~ $pattern ]]
pattern_rc=$?
if [ "$pattern_rc" -eq 2 ]; then
  echo '{"lookup_ok":false,"error":"invalid_pattern"}'
  exit 0
fi

clk_tck=$(getconf CLK_TCK 2>/dev/null || echo 100)
mem_total_kb=$(awk '/MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || echo 0)
page_size=$(getconf PAGESIZE 2>/dev/null || echo 4096)

read_proc_cpu() {
  local pid="$1"
  awk '{print $14+$15}' "/proc/$pid/stat" 2>/dev/null || echo 0
}

declare -A first_cpu
matched_pids=""
matched_count=0
for stat in /proc/[0-9]*/stat; do
  [ -r "$stat" ] || continue
  pid=${stat#/proc/}
  pid=${pid%/stat}
  comm=$(tr -d '\0' < "/proc/$pid/comm" 2>/dev/null || true)
  cmdline=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)
  matched=0
  if [ -n "$comm" ] && [[ "$comm" =~ $pattern ]]; then
    matched=1
  elif [ -n "$cmdline" ] && [[ "$cmdline" =~ $pattern ]]; then
    matched=1
  fi
  if [ "$matched" -eq 1 ]; then
    matched_pids="$matched_pids $pid"
    matched_count=$((matched_count + 1))
    first_cpu[$pid]=$(read_proc_cpu "$pid")
  fi
done

cpu_usage=0
memory_rss=0
memory_usage=0
num_threads=0
num_fds=0
if [ "$matched_count" -gt 0 ]; then
  sleep 0.2
  for pid in $matched_pids; do
    [ -d "/proc/$pid" ] || continue
    second_cpu=$(read_proc_cpu "$pid")
    first=${first_cpu[$pid]:-0}
    delta=$((second_cpu - first))
    if [ "$delta" -lt 0 ]; then
      delta=0
    fi
    cpu_usage=$(awk -v cur="$cpu_usage" -v delta="$delta" -v hz="$clk_tck" 'BEGIN { printf "%.4f", cur + (delta / hz) / 0.2 * 100 }')
    rss_pages=$(awk '{print $2}' "/proc/$pid/statm" 2>/dev/null || echo 0)
    rss_bytes=$((rss_pages * page_size))
    memory_rss=$((memory_rss + rss_bytes))
    threads=$(awk '/Threads:/ {print $2}' "/proc/$pid/status" 2>/dev/null || echo 0)
    num_threads=$((num_threads + threads))
    fds=$(ls "/proc/$pid/fd" 2>/dev/null | wc -l | tr -d ' ')
    num_fds=$((num_fds + fds))
  done
  if [ "$mem_total_kb" -gt 0 ]; then
    memory_usage=$(awk -v rss="$memory_rss" -v total="$mem_total_kb" 'BEGIN { printf "%.4f", (rss / 1024) / total * 100 }')
  fi
fi

port_json=""
if [ -n "$ports_csv" ]; then
  IFS=',' read -r -a port_items <<< "$ports_csv"
  for port in "${port_items[@]}"; do
    [ -n "$port" ] || continue
    result_code=2
    if command -v timeout >/dev/null 2>&1; then
      if timeout 3 bash -c "echo >/dev/tcp/${probe_address}/${port}" >/dev/null 2>&1; then
        result_code=0
      fi
    elif bash -c "echo >/dev/tcp/${probe_address}/${port}" >/dev/null 2>&1; then
      result_code=0
    fi
    if [ -n "$port_json" ]; then
      port_json="$port_json,"
    fi
    port_json="$port_json{\"port\":\"$port\",\"result_code\":$result_code}"
  done
fi

printf '{"lookup_ok":true,"matched_count":%s,"cpu_usage":%s,"memory_usage":%s,"memory_rss":%s,"num_threads":%s,"num_fds":%s,"ports":[%s]}\n' \
  "$matched_count" "$cpu_usage" "$memory_usage" "$memory_rss" "$num_threads" "$num_fds" "$port_json"
