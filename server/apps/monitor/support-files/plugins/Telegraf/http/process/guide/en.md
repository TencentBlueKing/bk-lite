# Remote process monitoring guide

The collector logs in to the target host over SSH or WinRM and collects matched process metrics. No new collector is installed on the target. Local process monitoring stays available.

## Before you start

- Linux uses SSH. Authentication can be a password or a private key. An empty port defaults to `22`.
- Nothing is installed on the target. Like remote host collection, Linux only needs bash and Windows needs PowerShell 3.0 or later.
- Match rules are case-sensitive regular expressions against the process name or command line, for example `java.*order\.jar`, `app\d` or `(?i)nginx`. Linux does not support lookarounds, backreferences or `\b`; such a row fails with an explanatory error.
- Rows with the same target IP, account and credential are collected in one login per interval. Each row is still reported separately.
- Windows uses WinRM password authentication. The default protocol is HTTPS, and an empty port defaults to `5986`.
- The selected node is the collector node, not the target host.
- Every row needs a target host IP, a process name and a match rule.
- An empty port means no port probe. When ports are set, the probe defaults to `127.0.0.1` on the target host.

## Steps

1. Choose the operating system and fill credentials the same way as remote host collection.
2. Keep the metric type on Process Statistics. Enable Port Probe only when you need port checks.
3. The interval defaults to `60` seconds.
4. Select a collector node, then fill the target host IP, process name and match rule.
5. Fill ports when probing is required. If the process listens on a non-loopback address on the target, change the probe address.
6. The instance name defaults to process name plus target host IP and must be unique in the table.
7. Save and wait for at least one collection interval.

## After onboarding

After one interval, the process should appear in the process list. Credential or reachability failures are shown the same way as remote host collection.
