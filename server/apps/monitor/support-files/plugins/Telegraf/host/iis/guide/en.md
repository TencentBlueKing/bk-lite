# IIS monitoring guide

The collector must be installed on the Windows host that runs IIS. It reads local performance counters and probes the site over HTTP.

## Before you start

- The selected node is the IIS host.
- If the hostname and site URL are both empty, the probe uses `http://127.0.0.1/`.
- If only the hostname is set, the probe uses `http://<host>/`.
- A site URL overrides both. For HTTPS with a self-signed certificate, skip certificate verification. That switch is off by default.

## Steps

1. Keep the metric types on performance counters and HTTP probes.
2. Leave the hostname and site URL empty when the site is the local default site.
3. Otherwise enter a hostname, or enter the site URL directly.
4. The HTTP timeout defaults to `5` seconds and the interval defaults to `60` seconds.
5. In the instance table, select the collector node on that IIS host and enter the instance name. Group is optional.
6. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Metric types | Yes | Performance counters and HTTP probes by default. |
| Hostname | No | Used to build the default site URL. |
| Site URL | No | Empty uses the hostname or the local loopback URL. |
| Skip certificate verification | No | Off by default. Turn on for a self-signed HTTPS certificate. |
| HTTP timeout | No | Seconds. Default `5`. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node on the IIS host. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, IIS performance counters and the site probe result should appear.

## Troubleshooting

### The site probe fails

- The collector is not on the IIS host.
- The site is not at the root path, or it uses HTTPS. Enter the full site URL.
- The HTTPS certificate is not trusted and verification was not skipped.
