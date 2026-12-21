# -- coding: utf-8 --
# @File: init_field_groups.py
# @Time: 2026/1/4
# @Author: windyzhao
import json

from django.core.management.base import BaseCommand

from apps.cmdb.constants.constants import MODEL
from apps.cmdb.graph.drivers.graph_client import GraphClient
from apps.cmdb.models.field_group import FieldGroup
from apps.cmdb.services.model import ModelManage


class Command(BaseCommand):
    help = "为所有现有模型初始化字段分组（从模型属性中提取现有分组）"

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="强制重新创建分组（会删除已存在的分组记录）",
        )
        parser.add_argument(
            "--missing-only",
            action="store_true",
            help="只补缺失分组和未入组字段，不改已有分组顺序",
        )

    def handle(self, *args, **options):
        force = options.get("force", False)
        missing_only = options.get("missing_only", False)
        error_count = 0

        self.stdout.write(self.style.SUCCESS("开始初始化字段分组..."))
        model_count = 0
        # 1. 获取所有模型
        with GraphClient() as ag:
            models, _ = ag.query_entity(MODEL, [])

        # 2. 为每个模型提取并创建分组。分组一次读出，内容和顺序没变则不写。
        total_created = 0
        total_skipped = 0
        total_updated = 0
        model_ids = [model.get("model_id") for model in models if model.get("model_id")]
        prefetched_groups = {}
        if not force:
            for group in FieldGroup.objects.filter(model_id__in=model_ids):
                prefetched_groups.setdefault(group.model_id, {})[group.group_name] = group

        for model in models:
            model_id = model.get("model_id")
            model_name = model.get("model_name", model_id)

            self.stdout.write(f"\n处理模型: {model_id} ({model_name})")

            # 检查是否已有分组
            existing_groups = FieldGroup.objects.filter(model_id=model_id)

            if force and existing_groups.exists():
                # 强制模式：删除已有分组
                count = existing_groups.count()
                existing_groups.delete()
                self.stdout.write(self.style.WARNING(f"  删除模型 {model_id} 的 {count} 个已有分组"))

            # 解析模型属性，提取分组信息
            attrs = ModelManage.parse_attrs(model.get("attrs", "[]"))

            if not attrs:
                self.stdout.write(self.style.WARNING(f"  模型 {model_id} 没有属性，跳过"))
                total_skipped += 1
                continue

            # 收集所有不重复的分组名称（保持顺序）
            group_names = []
            group_name_set = set()

            for attr in attrs:
                attr_group = attr.get("attr_group")
                if attr_group and attr_group not in group_name_set:
                    group_names.append(attr_group)
                    group_name_set.add(attr_group)

            # 处理没有分组的字段
            has_ungrouped = any(not attr.get("attr_group") for attr in attrs)

            if not group_names:
                # 如果没有任何分组，创建一个默认分组
                group_names = ["默认分组"]
                has_ungrouped = True

            # 创建或更新分组记录
            created_count = 0
            updated_count = 0
            try:
                if force:
                    existing_groups_dict = {}
                else:
                    existing_groups_dict = prefetched_groups.get(model_id, {})

                for idx, group_name in enumerate(group_names, start=1):
                    # 收集该分组下的所有属性ID（按attrs中的顺序）
                    group_attr_orders = [attr.get("attr_id") for attr in attrs if attr.get("attr_group") == group_name and attr.get("attr_id")]

                    if group_name in existing_groups_dict:
                        group = existing_groups_dict[group_name]
                        current_orders = group.attr_orders or []
                        if missing_only:
                            append_ids = [attr_id for attr_id in group_attr_orders if attr_id not in current_orders]
                            if not append_ids:
                                continue
                            group.attr_orders = [*current_orders, *append_ids]
                            group.save(update_fields=["attr_orders"])
                            updated_count += 1
                            self.stdout.write(self.style.SUCCESS(f"  ✓ 追加分组 '{group_name}' 字段 {len(append_ids)} 个"))
                            continue
                        # 内容和顺序都没变时不写库
                        if group.order == idx and current_orders == group_attr_orders:
                            continue
                        group.attr_orders = group_attr_orders
                        group.order = idx
                        group.save(update_fields=["attr_orders", "order"])
                        updated_count += 1
                        self.stdout.write(self.style.SUCCESS(f"  ✓ 更新分组 '{group_name}' (order: {idx}, 包含 {len(group_attr_orders)} 个属性)"))
                    else:
                        # 创建新分组
                        FieldGroup.objects.create(
                            model_id=model_id,
                            group_name=group_name,
                            order=idx,
                            is_collapsed=False,
                            description="从模型属性中提取的分组",
                            created_by="system",
                            attr_orders=group_attr_orders,
                        )
                        created_count += 1
                        self.stdout.write(self.style.SUCCESS(f"  ✓ 创建分组 '{group_name}' (order: {idx}, 包含 {len(group_attr_orders)} 个属性)"))

                total_created += created_count
                total_updated += updated_count

                # 如果有未分组的字段，将它们分配到第一个分组
                if has_ungrouped:
                    target_group = group_names[0]
                    updated = False

                    for attr in attrs:
                        if not attr.get("attr_group"):
                            attr["attr_group"] = target_group
                            updated = True

                    if updated:
                        with GraphClient() as ag:
                            ag.set_entity_properties(
                                MODEL,
                                [model["_id"]],
                                {"attrs": json.dumps(attrs)},
                                {},
                                [],
                                False,
                            )
                        from apps.cmdb.display_field import ExcludeFieldsCache

                        ExcludeFieldsCache.invalidate_model_attrs(model_id)
                        self.stdout.write(self.style.SUCCESS(f"  ✓ 将未分组的字段分配到 '{target_group}'"))

                        # 更新目标分组的attr_orders，补充未分组的字段
                        target_group_obj = FieldGroup.objects.get(model_id=model_id, group_name=target_group)
                        ungrouped_attr_ids = [attr.get("attr_id") for attr in attrs if attr.get("attr_group") == target_group and attr.get("attr_id")]
                        if missing_only:
                            current_orders = target_group_obj.attr_orders or []
                            append_ids = [attr_id for attr_id in ungrouped_attr_ids if attr_id not in current_orders]
                            if append_ids:
                                target_group_obj.attr_orders = [*current_orders, *append_ids]
                                target_group_obj.save(update_fields=["attr_orders"])
                        else:
                            target_group_obj.attr_orders = ungrouped_attr_ids
                            target_group_obj.save(update_fields=["attr_orders"])

            except Exception as e:
                error_count += 1
                self.stdout.write(self.style.ERROR(f"  ✗ 为模型 {model_id} 创建分组失败: {str(e)}"))

            model_count += 1

        # 3. 输出统计信息
        self.stdout.write("\n" + "=" * 60)
        self.stdout.write(self.style.SUCCESS("初始化完成！"))
        self.stdout.write(f"  - 处理模型数: {model_count}")
        self.stdout.write(f"  - 创建分组数: {total_created}")
        self.stdout.write(f"  - 更新分组数: {total_updated}")
        self.stdout.write(f"  - 跳过模型数: {total_skipped}")
        self.stdout.write("=" * 60)
        if error_count:
            return False
        return None
