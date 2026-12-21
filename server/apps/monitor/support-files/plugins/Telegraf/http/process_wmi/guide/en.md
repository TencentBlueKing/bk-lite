# Remote process WMI guide

The collector reads matched processes from the target Windows host over WMI. No new collector is installed on the target. Credentials and failure display follow the existing Windows WMI host collection.

## Before you start

- The collector node can reach WMI on the target host.
- Use an account with query permission, such as `DOMAIN\user` or `user@domain`.
- The default namespace is `root\cimv2`.
- Every row needs a target host, a process name and a match rule.
- An empty port means no port check. When ports are set, the check defaults to listen state on `127.0.0.1` of the target host. The check reads `MSFT_NetTCPConnection`, available on Windows Server 2012 / Windows 8 and later; older systems report no port result instead of a false failure.

## Steps

1. Fill in the username and password.
2. Keep the metric type on Process Statistics. Enable Port Probe only when you need port checks.
3. The timeout defaults to `60` seconds and the interval defaults to `60` seconds.
4. Select a collector node, then fill the target host, process name and match rule.
5. Save and wait for at least one collection interval.
