# Active Directory monitoring guide

The collector must be installed on the domain controller. It reads local performance counters and probes the local LDAP and LDAPS ports.

## Before you start

- The selected node is the domain controller, not another Windows host.
- LDAP probes local port `389` and LDAPS probes local port `636` by default.
- The probe timeout defaults to `5` seconds.

## Steps

1. Keep the metric types on performance counters and port probes.
2. Leave the LDAP port, LDAPS port, and probe timeout unchanged when the domain controller uses the default ports.
3. The interval defaults to `60` seconds.
4. In the instance table, select the collector node on that domain controller and enter the instance name. Group is optional.
5. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Metric types | Yes | Performance counters and network port probes by default. |
| LDAP port | No | Local TCP probe. Default `389`. |
| LDAPS port | No | Local TCP probe. Default `636`. |
| Probe timeout | No | Seconds. Default `5`. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node on the domain controller. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, domain-controller performance counters and the LDAP and LDAPS probe results should appear.

## Troubleshooting

### The port probe fails

- The collector is not on the domain controller, so it probes the wrong machine.
- The domain controller uses non-default LDAP or LDAPS ports, but the form still has the defaults.
- The probe timeout is shorter than the local response.
