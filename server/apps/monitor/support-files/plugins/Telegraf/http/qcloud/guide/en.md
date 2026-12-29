# Tencent Cloud monitoring guide

One configuration can select several regions. On create, SecretId and SecretKey are used to load the region list. After saving, the collector reads resources and metrics for every selected region.

## Before you start

- The collector node must reach the Tencent Cloud API.
- Prepare a SecretId and SecretKey pair.
- The period defaults to `300` seconds. Raise it when many regions or resources are selected. Timed-out results are discarded.
- The key must be able to list CVM, direct connect gateways, load balancers, and buckets, and call Cloud Monitor `GetMonitorData`.
- Collection covers CVM, direct connect gateways, load balancers, and buckets. Bucket capacity comes from monitoring metrics and is delayed by about 2 hours. A bucket has no capacity limit, so remaining space and usage rate are not collected.

## Steps

1. Enter the SecretId and SecretKey.
2. After the region list loads, select the regions to collect. If the list is empty, check the keys and refresh.
3. Leave the period at `300` seconds. Raise it when many regions are selected.
4. In the instance table, select the collector node and fill in the instance name and group. Group is required.
5. Save, then wait at least one collection period.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| SecretId | Yes | Tencent Cloud API key ID. |
| SecretKey | Yes | Matching secret. An existing configuration can replace it from the edit icon. |
| Regions | Yes | Multi-select. All selected regions are collected. |
| Collection Period | Yes | Seconds. Default `300`. Also the timeout. |
| Node | Yes | Collector node that can reach the Tencent Cloud API. |
| Instance Name | Yes | Name shown in the platform. |
| Group | Yes | Instance group. |

## After saving

After one collection period, resources and metrics in the selected regions should appear. Bucket capacity can lag by about 2 hours. Backend CPU and memory appear only when the backend is a CVM with the monitoring agent installed.

## Troubleshooting

### The region list is empty

- SecretId and SecretKey are not a pair, or they cannot list regions.
- Both keys are required on create before the region list loads.

### Only some regions have data

- Unselected regions are not collected. Edit the configuration and select them.
- Too many regions caused a timeout. Raise the collection period.
