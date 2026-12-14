# 节点心跳间隔按节点错开

Status: implemented

## Problem Statement

Sidecar 每轮结束后固定睡服务端下发的 `update_interval` 秒。现在每台节点都是 30 秒。一批机器同时开机、同时重启，或服务端把排队心跳一起放行时，下一轮会重新对齐。

## Solution

返回 `202` 时，`update_interval` 用节点 id 现算：`30 + 偏移`。偏移是节点 id 的固定余数，范围 0 到 9 秒。同一台节点每次得到同一个数。`304` 仍然没有响应体，Sidecar 继续睡上一次 `202` 拿到的秒数。

不新增字段，不改安装页。

## Implementation Decisions

- 计算放在 `heartbeat_interval_for`。基准秒数沿用 `DEFAULT_UPDATE_INTERVAL`。
- 只改 `202` 响应里的那一个数。`304` 路径不动。
- 在线窗口仍是 60 秒。

## Testing Decisions

- 同一节点 id 两次计算结果相同，结果落在 30 到 39。一批 id 不只得到一个值。
- 心跳 `202` 的 `configuration.update_interval` 等于该节点 id 的计算结果。

## Out of Scope

- 把间隔存进节点表，或给已有节点做回填。
- 安装页或节点策略里让用户填写心跳间隔。
- 修改 60 秒在线窗口。
- 修改 Sidecar 并发闸门。

## Completion Evidence

- 2026-12-10：`server` 下 sqlite 跑 `apps/node_mgmt/tests/test_heartbeat_interval.py`，2 项通过。同一节点 id 的间隔稳定且落在 30 到 39；`202` 的 `update_interval` 等于该节点 id 的计算结果。
