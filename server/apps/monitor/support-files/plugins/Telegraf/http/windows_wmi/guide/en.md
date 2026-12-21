# Windows WMI monitoring guide

The collector queries the target Windows host over WMI for CPU, memory, disk, network, process, and system metrics. The account can be `DOMAIN\user` or `user@domain`.

## Before you start

- The collector node must be able to query WMI on the target.
- Use an account that is allowed to run WMI queries.
- Leave the namespace at `root\cimv2` unless the host uses another namespace.
- Services are not collected by default. Stop alerts apply only for named services.

## Steps

1. Enter the target IP, username, and password.
2. Keep the namespace at `root\cimv2`.
3. Leave filesystem types empty to collect all types. The exclude list wins over the include list.
4. Timeout and interval both default to `60` seconds. Raise the timeout first when the host is slow.
5. In the instance table, select the collector node and repeat the host and instance name. Group is optional.
6. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Target IP | Yes | Windows host address. The host in the instance table is also required. |
| Username | Yes | `DOMAIN\user` or `user@domain`. |
| Password | Yes | Password for that account. |
| Namespace | No | Default `root\cimv2`. |
| Include filesystem types | No | Comma-separated, for example `NTFS,ReFS`. |
| Exclude filesystem types | No | Denylist wins. |
| Windows service scope | No | Default none. All services is view-only. |
| Service names | No | Used for named scope. Case-insensitive. |
| Timeout | No | WMI connect and query timeout. Default `60` seconds. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node that runs the WMI query. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, CPU, memory, and disk metrics should appear.

## Troubleshooting

### Query failed

- The username is not `DOMAIN\user` or `user@domain`.
- The account cannot query WMI, or a firewall blocks the collector node.
- The namespace was changed to a namespace that does not exist. Set it back to `root\cimv2`.
- The timeout is shorter than a full query. Raise the timeout first.
