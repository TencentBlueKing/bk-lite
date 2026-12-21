# Docker monitoring guide

The collector connects to the Docker daemon. The endpoint chooses a local socket or a remote TCP address.

## Before you start

- Local Docker: the collector node is the Docker host. Use `unix:///var/run/docker.sock`, and the collector process must be able to read that socket.
- Remote Docker: use `tcp://host:2375`, or the port the daemon actually listens on. The collector node must reach that address.
- Do not point a collector node at a socket that exists only on another host.

## Steps

1. Enter the endpoint. The usual local socket is `unix:///var/run/docker.sock`.
2. The interval defaults to `60` seconds.
3. In the instance table, select the collector node and repeat the endpoint and instance name. Group is optional.
4. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| Endpoint | Yes | `unix:///var/run/docker.sock` or `tcp://host:port`. Also required in the instance table. |
| Interval | Yes | Seconds. Default `60`. |
| Node | Yes | Collector node that opens the connection. A Unix socket requires the Docker host itself. |
| Instance Name | Yes | Name shown in the platform. |
| Group | No | Instance group. |

## After saving

After one collection period, container and daemon metrics should appear.

## Troubleshooting

### Connection failed

- A remote node was given a `unix://` socket. Use a socket that exists on that node, or switch to `tcp://`.
- The TCP port is not the port the daemon listens on.
- The collector process cannot read `docker.sock`.
