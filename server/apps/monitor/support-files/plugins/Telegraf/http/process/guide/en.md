# Remote process monitoring guide

The collector logs in to the target host over SSH or WinRM and collects matched process metrics. No new collector is installed on the target. Local process monitoring stays available.

## Before you start

- Linux uses SSH. Authentication can be a password or a private key. An empty connection port defaults to `22`. The password field stays required on the form.
- Nothing is installed on the target. Like remote host collection, Linux only needs bash and Windows needs PowerShell 3.0 or later.
- Match rules are case-sensitive regular expressions against the command line, the same as local process monitoring, for example `java.*order\.jar`, `app\d` or `(?i)nginx`. Linux does not support lookarounds or backreferences; such a row fails with an explanatory error.
- Rows with the same target IP, account and credential are collected in one login per interval. Each row is still reported separately.
- Windows uses WinRM password authentication, not an SSH key. The default protocol is HTTPS, and an empty connection port defaults to `5986`. Keep authentication on NTLM. Basic requires Basic authentication on the target, which is usually off. Turn off WinRM certificate verification for a self-signed certificate.
- The selected node is the collector node, not the target host.
- Every row needs a target host IP, a process name and a match rule.
- An empty probe port means no port probe. When probe ports are set, the probe runs on the target host and defaults to `127.0.0.1` there, not on the collector node.

## Steps

1. Choose the operating system.
2. On Linux, enter the password for password authentication, or the private key for key authentication. The key passphrase is optional. The password field stays required on the form.
3. On Windows, enter the username and password. Keep authentication on NTLM. Leave the connection port empty to use the default.
4. Keep the metric type on Process Statistics. Enable Port Probe only when you need port checks. The probe port and probe address columns appear only then.
5. The interval defaults to `60` seconds.
6. Select a collector node, then fill the target host IP, process name and match rule.
7. Fill probe ports when probing is required. If the process listens on a non-loopback address on the target, change the probe address.
8. The instance name defaults to process name plus target host IP and must be unique in the table. Group is optional.
9. Save and wait for at least one collection interval.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Operating system | Yes | `linux` or `windows`. Default Linux. |
| Username | Yes | SSH or WinRM user. |
| Linux authentication | No | Linux only. `password` or `private_key`. |
| Password | Yes | SSH or WinRM password. Still required when using a key. |
| SSH private key | No | Linux key authentication only. |
| SSH private key passphrase | No | Fill when the key has a passphrase. |
| Connection port | No | The Port field above the table. Linux defaults to 22. Windows WinRM defaults to 5986. |
| WinRM protocol | No | Windows only. `https` or `http`. Default HTTPS. |
| WinRM authentication | No | Windows only. `ntlm` is recommended. |
| Verify WinRM certificate | No | Windows only. Off by default. Leave it off for a self-signed certificate. |
| Collector node | Yes | Collector node that can reach the target host. |
| Target host IP | Yes | Host that runs the process. |
| Process name | Yes | Display name stored as process_name. |
| Match rule | Yes | Matches the command line, the same as local process monitoring. |
| Probe ports | No | The Ports column in the table, comma-separated. Empty means no probe. Shown only after Port Probe is enabled. |
| Probe address | No | Defaults to `127.0.0.1`. The probe runs on the target host, not the collector node. |
| Instance name | Yes | Defaults to process name plus target host IP. Unique in the table. |
| Interval | Yes | Seconds. Default `60`. |
| Group | No | Instance group. |

## After onboarding

After one interval, the process should appear in the process list. Credential or reachability failures are shown the same way as remote host collection.

## Troubleshooting

### The process is not matched

- The match rule is the display name and does not match the real command line.
- The target host IP, account or connection port is wrong.

### Login fails

- Linux key authentication used the public key, or the private key does not match the user.
- Windows uses Basic, but the target does not have Basic authentication enabled. Switch back to NTLM.
- HTTPS WinRM has certificate verification on, and the certificate is self-signed.
- The connection port does not match the protocol, for example HTTPS with `5985`.

### The port probe fails

- Probe ports were left empty, so no probe runs.
- The process is not listening on the probe address. The probe runs on the target host. `127.0.0.1` is that host, not the collector node.
