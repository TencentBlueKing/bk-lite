# Host monitoring guide

This plugin runs on the collector node of the host being monitored. It reads local CPU, disk, disk IO, memory, network, process, and system metrics. It is not a remote SSH or WinRM integration.

## Before you start

- The collector node is the host you want to monitor.
- The default metrics are CPU, disk, disk IO, memory, network, processes, and system. Select GPU only when you need it.
- Excluded filesystem types win over the include list. tmpfs, devtmpfs, overlay, and vfat are excluded by default.

## Steps

1. Keep the default metric types unless you need a smaller set or GPU.
2. Leave include filesystem types empty to allow every type, or enter values such as `ext4,xfs`.
3. Keep the exclude list unless you intentionally need an excluded type.
4. The interval defaults to `60` seconds.
5. In the instance table, select the collector node on that host and enter the instance name. Group is optional.
6. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Metric types | Yes | Defaults to cpu, disk, diskio, mem, net, processes, and system. GPU is optional. |
| Include filesystem types | No | Comma-separated. Empty means no type limit. |
| Exclude filesystem types | No | Denylist wins over the include list. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node on the monitored host. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, local CPU, memory, and disk usage should appear.

## Troubleshooting

### A filesystem is missing

- Its type is on the exclude list. The denylist wins.
- The include list names other types, so the target filesystem was filtered out.

### Another machine has no data

- This plugin collects only the selected node's own host. Use remote host monitoring for a different machine.
