# vCenter monitoring guide

The collector reaches vCenter and reads virtualization metrics. The collection period defaults to `300` seconds and is also the timeout. Timed-out results are discarded.

## Before you start

- The collector node must reach the vCenter host.
- Use an account that can call the vCenter API.
- On a large vCenter, do not set the period below `300` seconds.

## Steps

1. Enter the vCenter host, username, and password. Host is a hostname or IP.
2. Leave the period at `300` seconds. Raise it for a large environment.
3. In the instance table, select the collector node and repeat the host and instance name. Group is optional.
4. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Host | Yes | vCenter hostname or IP. Also required in the instance table. |
| Username | Yes | User that calls the vCenter API. |
| Password | Yes | Password for that user. |
| Collection Period | Yes | Seconds. Default `300`. Also the timeout. |
| Node | Yes | Collector node that can reach vCenter. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, vCenter metrics should appear. If a run times out, raise the period and wait for the next one.

## Troubleshooting

### No data

- The collector node cannot reach the host, or the username and password cannot sign in.
- The period is shorter than the environment needs, so the result is discarded. Use `300` seconds or more.
