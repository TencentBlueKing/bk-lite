# Redfish hardware monitoring guide

The collector reads hardware data from the server BMC over HTTPS Redfish. Use a read-only account.

## Before you start

- The collector node must reach the BMC management address.
- The port defaults to `443`.
- Certificate verification is on by default. Turn it off only for a self-signed certificate on a trusted management network.

## Steps

1. Enter the BMC IP, port, read-only username, and password.
2. Leave verification on when the certificate is publicly or enterprise trusted.
3. The interval defaults to `60` seconds.
4. In the instance table, select the collector node and repeat the IP and instance name. Group is optional.
5. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| IP | Yes | BMC or iDRAC management address. Also required in the instance table. |
| Port | Yes | Redfish HTTPS port. Default `443`. |
| Username | Yes | Read-only account. |
| Password | Yes | Password for that account. |
| Verify certificate | No | On by default. Turn off only for a trusted-network self-signed certificate. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node that opens HTTPS. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, BMC hardware metrics should appear.

## Troubleshooting

### Connection failed

- The port is not the BMC Redfish port. Most use `443`.
- The account does not have Redfish read-only permission.
- Verification is still on for a self-signed certificate, so the TLS handshake fails. Turn it off only on a trusted network.
