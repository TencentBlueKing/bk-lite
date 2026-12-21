# Hyper-V monitoring guide

The collector signs in to one Hyper-V host over WinRM and reads virtual-machine metrics on that host. This is a single-host WinRM integration, not a failover-cluster node list.

## Before you start

- The collector node must reach WinRM on the Hyper-V host.
- Use a WinRM account. Authentication defaults to NTLM.
- The scheme defaults to HTTP and the port defaults to `5985`. HTTPS uses `5986`.

## Steps

1. Enter the host IP, username, and password.
2. Keep port `5985` for HTTP. For HTTPS, set the scheme to `https` and the port to `5986`.
3. Leave authentication at NTLM.
4. For HTTPS with a self-signed certificate, leave certificate verification off.
5. Interval and timeout both default to `60` seconds. Raise the timeout when the host has many virtual machines.
6. In the instance table, select the collector node and repeat the host and instance name. Group is optional.
7. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Target IP | Yes | Hyper-V host address. The host in the instance table is also required. |
| Username | Yes | WinRM account. |
| Password | Yes | WinRM password. |
| Port | No | HTTP defaults to `5985`. HTTPS defaults to `5986`. |
| WinRM scheme | No | `http` or `https`. Default HTTP. |
| WinRM authentication | No | `ntlm` or `basic`. Prefer NTLM. |
| Verify WinRM certificate | No | Off by default. Keep off for self-signed certificates. |
| Interval | Yes | Seconds. Default `60`. |
| Timeout | Yes | One collection timeout. Default `60` seconds. |
| Node | Yes | Collector node that opens WinRM. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, virtual-machine metrics from that host should appear.

## Troubleshooting

### WinRM failed

- The scheme and port do not match, for example HTTPS still using `5985`.
- Authentication is Basic, but the host has not enabled Basic.
- HTTPS certificate verification is on for a self-signed certificate.
- The timeout is shorter than one collection. Raise the timeout before raising the interval.
