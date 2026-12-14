# ClickHouse Monitoring Guide

This capability collects runtime, query, write, storage, and replication data through the instance HTTP interface. The default port is `8123`. Do not enter `9000`.

## Prerequisites

- The collector node can reach the target host and HTTP port.
- Prepare an account that can sign in to the HTTP interface. When the account has not been changed, it is often `default`. Prefer a monitoring account that can only read runtime statistics.
- The account needs to see instance runtime status, table size, disk space, data changes, and queries that are still running.
- Leave the password empty when the account has none.
- Collection uses only the host and port entered on the page. It does not switch to the collector node itself.
- Collection assumes a self-hosted instance. On a hosted instance without permission to query the coordination service, coordination data may be empty while the other metrics still collect.

## Setup Steps

1. From the actual collector node, confirm the target address, HTTP port, account, and password.
2. Enter the username, password, host, HTTP port, and interval. The port default is `8123` and the interval default is `60` seconds.
3. In the monitored objects table, select the node and enter the host, port, instance name, and optional group. The port default is `8123`.
4. Save the configuration and wait for at least one collection interval.

## Pre-checks

The command below sends one trivial query to the HTTP interface. Replace the address, port, and account. Omit `--user` when the account has no password.

```bash
curl --fail --user monitor:password "http://db.example.com:8123/?query=SELECT%201"
```

The command should return `1`. If authentication, connectivity, or access is rejected, fix the network, port, and account before saving.

## Page Fields

| Field | Required | Description |
| --- | --- | --- |
| Username | Yes | HTTP interface account. Default `default`. |
| Password | No | Password for that account. Leave empty when there is no password. It is not written into the collection config in plain text. |
| Host | Yes | Instance hostname or IP, without a scheme. |
| Port | Yes | HTTP interface port. Default `8123`. Do not enter `9000`. |
| Interval | Yes | Collection interval in seconds. Default `60`. |
| Node | Yes | Collector node that can reach the instance HTTP interface. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Optional instance group. |

## After Setup

After one collection interval, confirm these metrics can be queried:

- Uptime
- Running Queries
- Query Rate
- Disk Free Space Ratio
- Memory Usage

Table data size, table parts, and table rows are shown per database and table. Disk free space ratio is shown per disk and means remaining space, not used space. Longest running query is shown per query type.

## Troubleshooting

### Authentication or connection failed

- Check the host, HTTP port, and account password. The port is the HTTP interface, `8123` by default, not `9000`.
- Confirm the collector node can reach that address.

### Signed in, but some data is empty

- Confirm the account can see runtime statistics, table size, disks, data changes, and running queries.
- On a standalone instance, or one without replicas, read-only replicas and maximum replica delay are usually `0`. Those alerts can be turned off when they do not apply.
- Older servers may not provide the failed query rate.
- On a hosted instance without coordination-service permission, coordination data may be empty. The other metrics are unaffected.

### Disk free space looks high

- This metric is the remaining-space ratio. A high value means more free space. A low value means the disk is running out of room.
