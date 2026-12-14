# Oracle Monitoring Guide

This capability runs Oracle-Exporter on the selected node, and Telegraf scrapes its local `/metrics` endpoint.

## Prerequisites

- The collector node can reach the Oracle database host and actual listener port.
- Prepare a dedicated monitoring account that can log in to the specified `service_name` and read the default metrics. Grant the RAC, ASM, archive, and Data Guard views only when the matching switch is on. Grant the underlying `V_$` / `DBA_` objects. Do not grant `DBA` or `SELECT ANY DICTIONARY`.
- The page requires an Oracle `service_name`, not a SID.
- Reserve an unused exporter listen port on the collector node. It is separate from the Oracle database port.
- The current page has no fields for a SID, TCPS, Wallet, or a custom connection string.

## Setup Steps

1. Have the DBA prepare a dedicated account. For a non-CDB, a single PDB, and RAC, create the user and grants in the container the collector actually connects to. A physical standby cannot create users or grants locally. Run them on the paired primary, in the same container, and verify on the standby after that redo has been applied. Grant `V_$` / `DBA_` objects, not the `V$` synonyms. Replace `<monitor_user>` and `<password>` with site values. Do not grant `DBA` or `SELECT ANY DICTIONARY`:

```sql
CREATE USER <monitor_user> IDENTIFIED BY "<password>";
GRANT CREATE SESSION TO <monitor_user>;

-- default metrics
GRANT SELECT ON V_$INSTANCE TO <monitor_user>;
GRANT SELECT ON V_$SESSION TO <monitor_user>;
GRANT SELECT ON V_$RESOURCE_LIMIT TO <monitor_user>;
GRANT SELECT ON V_$SYSSTAT TO <monitor_user>;
GRANT SELECT ON V_$PROCESS TO <monitor_user>;
GRANT SELECT ON V_$SYSMETRIC TO <monitor_user>;
GRANT SELECT ON V_$WAITCLASSMETRIC TO <monitor_user>;
GRANT SELECT ON V_$SYSTEM_WAIT_CLASS TO <monitor_user>;
GRANT SELECT ON V_$SGA TO <monitor_user>;
GRANT SELECT ON V_$SGASTAT TO <monitor_user>;
GRANT SELECT ON V_$PGASTAT TO <monitor_user>;
GRANT SELECT ON V_$PARAMETER TO <monitor_user>;
GRANT SELECT ON V_$DATAFILE TO <monitor_user>;
GRANT SELECT ON V_$LOG_HISTORY TO <monitor_user>;
GRANT SELECT ON V_$EVENTMETRIC TO <monitor_user>;
GRANT SELECT ON V_$EVENT_NAME TO <monitor_user>;
GRANT SELECT ON V_$LOCKED_OBJECT TO <monitor_user>;
GRANT SELECT ON V_$ASM_DISKGROUP_STAT TO <monitor_user>;
GRANT SELECT ON DBA_TABLESPACE_USAGE_METRICS TO <monitor_user>;
GRANT SELECT ON DBA_TABLESPACES TO <monitor_user>;
GRANT SELECT ON DBA_INDEXES TO <monitor_user>;
GRANT SELECT ON DBA_OBJECTS TO <monitor_user>;
GRANT SELECT ON DBA_USERS TO <monitor_user>;

-- Grant the following only when the matching switch is on. All four switches are off by default.
-- On a single instance without ASM, RAC, or Data Guard, keep those switches off and do not grant those objects.
-- If that single instance already uses archive logging, Collect Archive Logs can be turned on by itself. Grant the archive views first.
-- Collect RAC
GRANT SELECT ON GV_$INSTANCE TO <monitor_user>;
-- Collect ASM
GRANT SELECT ON V_$ASM_DISK_STAT TO <monitor_user>;
GRANT SELECT ON V_$ASM_ALIAS TO <monitor_user>;
GRANT SELECT ON V_$ASM_DISKGROUP TO <monitor_user>;
GRANT SELECT ON V_$ASM_FILE TO <monitor_user>;
-- Collect archive logs: V_$ARCHIVE_DEST, and V_$DATABASE to confirm archive mode. A single instance that already uses archive logging can receive these grants on its own.
-- A filesystem fast recovery area also needs V_$RECOVERY_FILE_DEST. An ASM disk group also needs V_$ASM_DISKGROUP.
GRANT SELECT ON V_$RECOVERY_FILE_DEST TO <monitor_user>;
-- Collect Data Guard: V_$DATAGUARD_STATS. V_$DATABASE is also required when Data Guard is on.
-- Transport lag and apply lag exist only on the physical standby. Grant on the paired primary, and point the collector at the standby.
GRANT SELECT ON V_$DATAGUARD_STATS TO <monitor_user>;
GRANT SELECT ON V_$DATABASE TO <monitor_user>;
GRANT SELECT ON V_$ARCHIVE_DEST TO <monitor_user>;
```

The views for the default metrics are always required. ASM, RAC, archive, and Data Guard views are required only when the matching switch is on. Grant them before enabling a switch, and keep unused features off to avoid useless queries and extra overhead. On a single instance without ASM, RAC, or Data Guard, keep those switches off. If that single instance already uses archive logging, Collect Archive Logs can be turned on by itself. Use a local user for a non-CDB or a single PDB. Use a `C##` common user only when monitoring multiple containers from the CDB root. Where to run the statements for each architecture is in "Where to grant, by architecture".

2. From the actual collector node, validate the database host, port, `service_name`, and monitoring account.
3. Enter the username, password, service name, database host, and database port. All four switches are off by default. On a single instance without ASM, RAC, or Data Guard, keep those switches off. If that single instance already uses archive logging, Collect Archive Logs can be turned on by itself. Grant the matching views before turning any switch on.
4. Leave the restart interval empty to skip automatic restart. Include a unit, such as `24h`, `12h`, or `30m`. Use `h`, `m`, or `s`. Do not enter a number alone. Then enter an unused listen port and the interval (default `60` seconds).
5. In the monitored objects table, select the node and enter the listen port, host, port, instance name, and optional group.
6. Save the configuration and wait for at least one collection interval.

## Where to grant, by architecture

The `CREATE USER` / `GRANT` block above is the privilege list. Which database and container you run it in depends on the architecture. A grant in the wrong container, or run on the standby itself, can succeed on the primary while the database the collector connects to still rejects the query.

| Architecture | Account | Where to run it | Collector connection |
| --- | --- | --- | --- |
| Non-CDB | Local user | That database | That database's `service_name` |
| One PDB | Local user in that PDB | That PDB. A user created only in `CDB$ROOT` is not visible to a PDB session | That PDB's `service_name` |
| Monitoring several containers from the root | `C##` common user | The root container | The root `service_name` |
| RAC | The same database-level user as a single instance | Once, on any open instance. The dictionary is shared, so do not create the user again per node | Each instance or SCAN `service_name`, with the same account |
| Physical standby | The account the standby exporter actually uses | The paired primary, in the same container | The standby host and `service_name` |

Verify with the same username, password, and `service_name` the collector uses. A successful query on the primary does not show that the standby, or another PDB, has the grant.

### Physical standby

A physical standby normally stays `MOUNTED` while it applies redo. The database is not open. That is the expected state. A read-only open standby also cannot change the data dictionary. Neither state accepts `CREATE USER` or `GRANT` on the standby. Grant on the paired primary in the same container, wait until that redo is applied, then verify on the standby.

- When the primary and the standby use the same account name, grant that account on the primary. A physical standby replicates users and privileges, so the same account appears on the standby. The grant does not name the standby address, and you do not create another user on the standby.
- When the primary collector uses `USER_A` and the standby collector uses `USER_B`, grant `USER_B` on that primary. Granting only `USER_A` leaves `USER_B` without the privilege on the standby. A primary that does not ship redo to this standby will not replicate the grant, even when the account name matches.

Transport lag and apply lag come from `V$DATAGUARD_STATS` on the standby. Turning on Collect Data Guard on the primary does not produce those two metrics. Turn the switch on for the collector that connects to the physical standby. The grant still runs on the paired primary.

While the standby stays `MOUNTED`, `V$` metrics such as sessions, waits, SGA, PGA, and Data Guard lag can be collected. Tablespace, unusable indexes, and invalid objects read `DBA_TABLESPACE_USAGE_METRICS`, `DBA_TABLESPACES`, `DBA_INDEXES`, `DBA_OBJECTS`, and `DBA_USERS`. Those queries raise `ORA-01219` while the database is not open. Missing metrics in that state are not a missing grant. The dictionary views can be queried after the standby is opened `READ ONLY` or `READ ONLY WITH APPLY`.

Run this on the standby to separate "database not open" from "grant not applied yet":

```sql
SELECT database_role, open_mode FROM v$database;
```

When the role is `PHYSICAL STANDBY` and the open mode is `MOUNTED`, missing tablespace metrics are expected. `ORA-01031` in the collector log means the privilege is missing or the grant has not been applied on the standby yet. `ORA-16000`, or a `GRANT` that the standby rejects, means the standby cannot change its data dictionary.

### RAC and ASM

RAC users and grants belong to the database, not to one node. Grant once on any open instance. Create a separate collector for each instance you want to show, using that instance's host and `service_name` and the same account. Oracle 11.2 and later can turn on Collect RAC with the same `GV_$INSTANCE` grant.

ASM metrics are queried through the database session on `V$ASM_` views. Do not log in to `+ASM` separately. Keep Collect ASM off when ASM is not in use. Grant `V_$ASM_DISKGROUP` when archives sit on an ASM disk group; the metrics report disk group capacity. Grant `V_$RECOVERY_FILE_DEST` when archives sit in a filesystem fast recovery area; the metrics report the area limit and used space. A directory outside the recovery area has no archive space metrics.

## Pre-checks

Use `sqlplus` to connect to the service. The command prompts for the password, so no password is placed on the command line:

```bash
sqlplus monitor@//db.example.com:1521/ORCLPDB1
```

After login, confirm that the account can query the required dynamic performance views. You can also check the TCP port first:

```bash
nc -vz db.example.com 1521
```

## Field Reference

| Field | Required | Description |
| --- | --- | --- |
| Username | Yes | Oracle monitoring account. |
| Password | Yes | Password for the account. |
| Service Name | Yes | Oracle `service_name`, not a SID. |
| Listen Port | Yes | Local port where Oracle-Exporter exposes `/metrics`. |
| Host | Yes | Oracle database host. |
| Port | Yes | Actual Oracle database listener port. |
| Interval | Yes | Collection interval in seconds; default `60`. |
| Collect ASM | No | Off by default. Keep it off when ASM is not in use. Grant the matching views before turning it on, to avoid useless queries and extra overhead. |
| Collect RAC | No | Off by default. Keep it off on a single instance without RAC. Grant the matching views before turning it on, to avoid useless queries and extra overhead. |
| Collect Archive Logs | No | Off by default. Keep it off when archive logging is not enabled. A single instance that already uses archive logging can turn this on by itself. Grant `V_$ASM_DISKGROUP` for an ASM disk group, or `V_$RECOVERY_FILE_DEST` for a filesystem fast recovery area. |
| Collect Data Guard | No | Off by default. Keep it off when Data Guard is not deployed. Transport lag and apply lag are collected on the physical standby. Grant in the same container on the paired primary, and turn the switch on after that redo is applied on the standby. |
| Query Timeout | No | Maximum wait for a single query, in seconds. The default is `5`. |
| Max Open Connections | No | Maximum number of database connections open at once. The default is `10`. |
| Max Idle Connections | No | Idle connections that may be kept. Enter 0 to keep none. When this value is not passed, the collector uses its built-in default of 10. New instances default to 10. |
| Restart Interval | No | Leave it empty to skip automatic restart. Include a unit, such as `24h`, `12h`, or `30m`. Use `h`, `m`, or `s`. Do not enter a number alone. |
| Node | Yes | Collector node that runs Oracle-Exporter. |
| Instance Name | Yes | Display name in the platform. |
| Group | No | Optional instance group. |

## Post-setup Verification

After saving and waiting for one interval, check the local endpoint with the configured listen port, for example:

```bash
curl --fail --silent --show-error "http://127.0.0.1:9161/metrics"
```

Then confirm that these metrics are queryable in the platform:

- `oracledb_up_gauge`
- `oracledb_uptime_seconds_gauge`
- `oracledb_sessions_value_gauge`
- `oracledb_tablespace_used_percent_gauge`

## Troubleshooting

### Login fails

- Distinguish `service_name` from SID, and check the host, database port, and account state.
- Validate through the interactive password prompt to avoid a false result caused by shell escaping.

### The exporter's local endpoint is unavailable

- Do not enter the database port in the Listen Port field.
- Check for a local port conflict and inspect the Oracle-Exporter process arguments and logs.

### Only some metrics are present

- A successful login does not prove access to every dynamic performance view. Use the actual query error in the collector log to grant the minimum required read access.
- Disk group capacity, free space, and usage are collected by default. Disk reads, writes, and space by file type appear only when Collect ASM is on and the account can read the matching views. RAC and Data Guard metrics appear only when the matching switch is on and the account can read the corresponding views. On a single instance without those components, keep the matching switches off.
- Archive space appears when Collect Archive Logs is on. An ASM disk group reports disk group capacity. A filesystem fast recovery area reports the area limit. A directory outside the recovery area has none of these three metrics.
- Keep an unused feature off to avoid useless queries and extra overhead.
- Tablespace, session, and resource metrics depend on different views; verify both privileges and whether the target instance provides the data. A physical standby that stays `MOUNTED` has no tablespace, unusable-index, or invalid-object metrics. See "Where to grant, by architecture".
