# CMDB 机房机柜布局

## 能力边界

- 机房俯视图放置机柜，机柜正视图放置设备。布局读写实例字段和关联，不另存图纸。
- 移出布局只拆当前容器关联并清空定位字段，不删除实例。
- 设备能否进入机柜正视图、放置列表、机房占用和 3D 机柜摘要，只由当前模型定义判定。

## 可上架条件

一个模型同时满足下面两条，才可以上架：

1. 存在模型关联：机柜 `contains` 该模型。
2. 模型具备字段 `rack_u_start` 和 `u_size`。

字段显示名可以不同，字段 ID 必须是这两个。缺任一条件的模型不能放置，其实例也不出现在机柜视图中。

内置 `security_device` 由模型种子提供这两个字段和 `rack contains security_device`。自定义模型由管理员自行补齐。主机、存储、磁带库默认不满足条件。

原来的 `switch`、`router`、`firewall`、`loadbalance`、`physcial_server` 继续可上架，因为它们已经满足同一套条件。运行期不以这 5 个模型 ID 作为门禁。

## 失去条件后的行为

模型后来删掉机柜关联，或删掉 `rack_u_start`、`u_size` 任一字段后，该模型实例从机柜正视图、机房占用和 3D 摘要中消失。系统不自动删除实例，不自动拆已有机柜关联，不自动清空实例上的 U 位值。

实例已关联机柜但未填起始 U 或占用 U 时，只要模型仍满足资格，进入「未分配 U 位」区。

## 放置与移出

- 放置写入点击的起始 U 和提交的占用 U，并保证 `rack_contains_<model_id>` 实例关联。
- U 段越界或重叠拒绝。同一 `1:n` 关联下，一台设备只能属于一个机柜。
- 移出只拆当前机柜关联并清空 `rack_u_start`，保留 `u_size` 和实例本身。
- 权限沿用资产列表：新建要新增，选已有与移出要编辑和该实例 Operate。

## 升级

存量环境在 `model_config.xlsx` 变更后，由现有 `model_init` 补上安全设备缺失字段和机柜关联。已有安全设备实例不会自动填 U，也不会自动上架。

## 验证接缝

- `server/apps/cmdb/services/rack_placeable.py`
- `server/apps/cmdb/tests/test_rack_placeable_models.py`
- `web/scripts/cmdb-rack-room-layout-test.ts`
- 变更规格：`specs/changes/cmdb-rack-view-placeable-models/spec.md`
