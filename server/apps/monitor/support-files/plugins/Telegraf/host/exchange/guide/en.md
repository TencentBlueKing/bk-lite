# Exchange monitoring guide

The collector must be installed on the Windows host that runs Exchange. It reads local performance counters and probes OWA and EWS.

## Before you start

- The selected node is the Exchange host.
- If the hostname and both URLs are empty, the probes use `https://127.0.0.1/owa` and `https://127.0.0.1/EWS/Exchange.asmx`.
- If only the hostname is set, OWA uses `https://<host>/owa` and EWS uses `https://<host>/EWS/Exchange.asmx`.
- Turn on skip certificate verification for a self-signed certificate. It is off by default.

## Steps

1. Keep the metric types on performance counters and HTTP probes.
2. Enter a hostname, or enter the OWA URL and EWS URL directly. Explicit URLs win over the hostname.
3. Skip certificate verification when the certificate is not trusted. The HTTP timeout defaults to `5` seconds.
4. The interval defaults to `60` seconds.
5. In the instance table, select the collector node on that Exchange host and enter the instance name. Group is optional.
6. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Metric types | Yes | Performance counters and HTTP probes by default. |
| Hostname | No | Used to build the default OWA and EWS URLs. |
| OWA URL | No | Empty uses the hostname or the local loopback URL. |
| EWS URL | No | Empty uses the hostname or the local loopback URL. |
| Skip certificate verification | No | Off by default. Turn on for self-signed certificates. |
| HTTP timeout | No | Seconds. Default `5`. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node on the Exchange host. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, Exchange performance counters and the OWA and EWS probe results should appear.

## Troubleshooting

### The HTTP probe fails

- The collector is not on the Exchange host, so the loopback address is not the mailbox server.
- The real OWA or EWS path differs from the default. Enter the full URL.
- The certificate is not trusted and verification was not skipped.
