# IPMI hardware monitoring guide

The collector reads BMC sensors and chassis power status over IPMI. The protocol is part of the connection string. Newer BMCs use `lanplus`.

## Before you start

- The collector node must reach the BMC IPMI address.
- Use a BMC username and password.
- The protocol defaults to `lanplus`. Keep LAN+ for newer IPMI, and do not clear the field.

## Steps

1. Enter the BMC IP, username, and password.
2. Leave the protocol at `lanplus`. Change it only when an older device requires another protocol.
3. The interval defaults to `60` seconds.
4. In the instance table, select the collector node and repeat the IP and instance name. Group is optional.
5. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| IP | Yes | BMC address. Also required in the instance table. |
| Username | Yes | IPMI user. |
| Password | Yes | Password for that user. |
| Protocol | No | Default `lanplus`. Newer IPMI uses LAN+. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node that opens IPMI. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, sensor readings or chassis power status should appear.

## Troubleshooting

### No sensor data

- The collector node cannot reach the BMC address.
- The username or password is not a BMC account.
- The protocol was cleared or changed. Set newer devices back to `lanplus`.
