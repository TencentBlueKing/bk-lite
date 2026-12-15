# Process monitoring guide

The collector matches processes on the local host by process name or a command-line fragment, and can optionally probe local TCP ports. Install it on the host where the process runs.

## Before you start

- The selected node is the host that runs the process.
- Every row needs a process name and a match rule.
- An empty port means no port probe. When ports are set, the probe address defaults to `127.0.0.1`.

## Steps

1. Keep the metric type on process statistics. Enable the network probe only when you need port checks.
2. The interval defaults to `60` seconds.
3. Add one table row per process. The process name is the display name. The match rule locates the process.
4. For a probe, enter ports separated by commas. If the process listens only on a non-loopback address, change the probe address to that address.
5. The instance name defaults to process name plus node, and must be unique in the form. Group is optional.
6. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Metric types | Yes | Process statistics by default. A network probe can be added. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node on the host that runs the process. |
| Process name | Yes | Display name stored as process_name. For example `nginx`. |
| Match rule | Yes | Matches the process name or a command-line fragment. |
| Ports | No | Comma-separated TCP ports. Empty means no probe. |
| Probe address | No | Defaults to `127.0.0.1`. Change it for non-loopback listeners. |
| Instance Name | Yes | Defaults to process name plus node. Unique in the form. |
| Group | No | Instance group. |

## After saving

After one collection period, the host process view should list the process by its process name. If ports were set, check the probe result as well.

## Troubleshooting

### The process is not matched

- The match rule is the display name and does not match the real process name or command line.
- The collector node is not the host where the process runs.

### The port probe fails

- Ports were left empty, so no probe runs.
- The process does not listen on the probe address. The default is only `127.0.0.1`.
