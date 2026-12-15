# Remote host monitoring guide

The collector signs in with SSH or WinRM and reads CPU, memory, disk, network, process, and system metrics. The collector does not have to run on the target, but it must reach the target address and port.

## Before you start

- Linux uses SSH. Choose password or private-key authentication. An empty port means `22`.
- Windows uses WinRM with a password. The protocol defaults to HTTPS, and an empty port means `5986`.
- Turn WinRM certificate verification off for a self-signed certificate.
- Windows services are not collected by default. Stop alerts apply only after you choose named services.

## Steps

1. Enter the target IP and operating system.
2. Linux: enter the username. For password login, enter the password. For a private key, paste the key; the key passphrase can be empty. The password field is still required on the form.
3. Windows: enter the username and password. Keep authentication at NTLM. Basic works only when the target has Basic authentication enabled, which is usually off.
4. Leave the port empty to use the default. Set it when Linux is not on 22, or when Windows uses HTTP (`5985`) or a non-default HTTPS port.
5. Leave filesystem types empty to collect all types. The exclude list wins over the include list.
6. The interval defaults to `60` seconds.
7. In the instance table, select the collector node and repeat the target IP and instance name. Group is optional.
8. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Target IP | Yes | Target address. Also required in the instance table. |
| Operating system | Yes | `linux` or `windows`. Default Linux. |
| Include filesystem types | No | Comma-separated, for example `ext4,xfs` or `NTFS,ReFS`. |
| Exclude filesystem types | No | Denylist wins. tmpfs and vfat are excluded by default. |
| Windows service scope | No | Windows only. Default is none. All services is view-only. |
| Service names | No | Used when scope is named services. Case-insensitive. |
| Username | Yes | SSH or WinRM user. |
| Linux authentication | No | `password` or `private_key`. Ignored on Windows. |
| Password | Yes | SSH or WinRM password. |
| SSH private key | No | Linux key authentication only. |
| SSH key passphrase | No | Only when the key has a passphrase. |
| Port | No | Linux defaults to 22. Windows WinRM defaults to 5986. |
| WinRM scheme | No | `https` or `http`. Default HTTPS. |
| WinRM authentication | No | Prefer `ntlm`. |
| Verify WinRM certificate | No | Off by default. Keep off for self-signed certificates. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node that opens SSH or WinRM. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, CPU, memory, disk, and network metrics should appear.

## Troubleshooting

### Login failed

- Linux key authentication used a public key, or the private key does not match the user.
- Windows Basic was selected, but the target has not enabled Basic authentication. Switch back to NTLM.
- HTTPS WinRM certificate verification is on for a self-signed certificate.
- The port does not match the scheme, for example HTTPS with `5985`.

### No service alerts

- The scope is still none, or all services. All services is for viewing only.
- Named services must match the Windows service name. Matching is case-insensitive.
