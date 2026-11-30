# OceanBase OCP integration

Stargazer scrapes OceanBase Cloud Platform (OCP) APIs for a compressed official set: the 33 Excel-priority alarms plus Realtime Metrics and zip-valued resource gauges.

## Prerequisites

- OCP 4.2+ (verified on 4.5.1)
- An account with `ALARM:READ` and monitor read permission
- Collector nodes can reach `https://<host>:8080`
- Stargazer runs on the selected node

## Fields

| Field | Meaning |
| --- | --- |
| OCP URL | Scheme and port, for example `https://ocp.example.com:8080` |
| Username / password | OCP Basic Auth |
| Interval | 60 seconds |

## Notes

- One monitor instance is one OCP endpoint. Clusters, tenants and hosts are derivative objects.
- Time series use the latest sample in the query window. Units follow the OCP catalog. Binlog, Log Service, OBKV and Agent pipeline keys are not collected.
- Of the 33 Excel-priority alarms, NTP is the host timeseries `ntp_offset_milliseconds >= 50ms`. The other 32 are active OCP events attached to the Excel Scope object (Host / Cluster / Tenant / Proxy / OCP); inactive types report 0. Numeric thresholds stay on the OCP side.
- This plugin is separate from the SQL Exporter "OceanBase" plugin. Collection goes through Stargazer HTTP.
