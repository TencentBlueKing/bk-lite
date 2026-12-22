# Remote process WMI guide

The collector reads matched processes from the target Windows host over WMI. No new collector is installed on the target. Credentials and failure display follow the existing Windows WMI host collection.

## Before you start

- The collector node can reach WMI on the target host.
- Use an account with query permission, such as `DOMAIN\user` or `user@domain`.
- The default namespace is `root\cimv2`.
- Every row needs a target host, a process name and a match rule.
- An empty probe port means no port check. When probe ports are set, the check matches `127.0.0.1` in the target listen table. It reads `MSFT_NetTCPConnection` and does not open a TCP connection from the collector. This requires Windows Server 2012 / Windows 8 or later; older systems report no port result instead of a false failure.

## Steps

1. Fill in the username and password.
2. Keep the metric type on Process Statistics. Enable Port Probe only when you need port checks. The probe port and probe address columns appear only then.
3. The timeout defaults to `60` seconds and the interval defaults to `60` seconds.
4. Select a collector node, then fill the target host, process name and match rule.
5. Fill probe ports when a check is required. If the process listens on a non-loopback address on the target, change the probe address.
6. The instance name defaults to process name plus target host and must be unique in the table. Group is optional.
7. Save and wait for at least one collection interval.

## Troubleshooting

### The process is not matched

- The match rule does not match the real process name or command line.
- The WMI account lacks permission, or WMI on the target host is unreachable.

### The port check has no result or shows down

- Probe ports were left empty, so no check runs.
- The process is not listening on the probe address. The check reads the target listen table. `127.0.0.1` is that host, not a connection opened from the collector.
- Systems older than Windows Server 2012 / Windows 8 do not have `MSFT_NetTCPConnection`, so no port result is reported.
