"""
目标检测相关的 Celery 任务
"""

from pathlib import Path

import yaml
from celery import shared_task

from apps.core.logger import mlops_logger as logger
from apps.mlops.tasks.image_publication import IMAGE_PUBLISH_OPTIONS, extract_splits, publish_image_dataset
from apps.mlops.utils.i18n import mlops_message_for_active_language


def prepare_class_mappings(train_meta: dict, val_meta: dict, test_meta: dict | None = None):
    """
    准备全局classes和各split的映射表

    新策略：从 metadata.classes 合并三个数据集的完整类别列表，构建恒等映射。
    如果同一 class_id 在不同 split 中对应不同类别名，则视为不可恢复的数据语义冲突，
    必须直接失败而不是继续发布。

    设计理念：
    1. 保留完整类别空间，支持预训练模型权重直接加载和微调
    2. 合并三个数据集的 classes，优先使用 train 的类别名称
    3. 构建恒等映射 {0→0, 1→1, ..., N→N}，保持原始 class_id 不变
    4. 检测类别名称冲突（同一 class_id 对应不同名称），发现冲突立即失败

    Args:
        train_meta: train数据的metadata，必须包含"classes"字段
        val_meta: validation数据的metadata，必须包含"classes"字段
        test_meta: test数据的metadata（可选），如果有则必须包含"classes"字段

    Returns:
        tuple: (global_classes, train_mapping, val_mapping, test_mapping, warnings)
            - global_classes: List[str] - 全局类别列表（合并三个数据集的完整 classes）
            - train_mapping: Dict[int, int] - 恒等映射 {i: i}
            - val_mapping: Dict[int, int] - 恒等映射 {i: i}
            - test_mapping: Dict[int, int] - 恒等映射 {i: i}
            - warnings: Dict - 包含类别冲突信息（如有）

    Raises:
        ValueError: 当 metadata 格式不正确或类别定义冲突时
    """
    # 1. 验证 metadata 格式
    if not train_meta or not isinstance(train_meta, dict):
        raise ValueError(mlops_message_for_active_language("error.train_meta_must_be_nonempty_dict"))

    train_classes = train_meta.get("classes")
    if not train_classes or not isinstance(train_classes, list):
        raise ValueError(mlops_message_for_active_language("error.train_meta_classes_must_be_nonempty_list"))

    if not val_meta or not isinstance(val_meta, dict):
        raise ValueError(mlops_message_for_active_language("error.val_meta_must_be_nonempty_dict"))

    val_classes = val_meta.get("classes")
    if not val_classes or not isinstance(val_classes, list):
        raise ValueError(mlops_message_for_active_language("error.val_meta_classes_must_be_nonempty_list"))

    test_classes = []
    if test_meta:
        if not isinstance(test_meta, dict):
            raise ValueError(mlops_message_for_active_language("error.test_meta_must_be_dict"))
        test_classes = test_meta.get("classes", [])
        if not isinstance(test_classes, list):
            raise ValueError(mlops_message_for_active_language("error.test_meta_classes_must_be_list"))

    # 2. 合并三个数据集的 classes，构建全局类别字典
    # 策略：以 train 为基准，补充 val 和 test 的类别
    # 冲突处理：同一 class_id 对应不同名称时直接失败，避免静默污染标签语义
    global_classes_dict = {}  # {class_id: class_name}
    conflicts = []  # 记录类别名称冲突

    # 优先处理 train 的类别
    for class_id, class_name in enumerate(train_classes):
        global_classes_dict[class_id] = class_name

    # 处理 val 的类别
    for class_id, class_name in enumerate(val_classes):
        if class_id in global_classes_dict:
            # 检测冲突：同一 class_id 但名称不同
            if global_classes_dict[class_id] != class_name:
                conflicts.append(
                    {
                        "class_id": class_id,
                        "train_name": global_classes_dict[class_id],
                        "val_name": class_name,
                    }
                )
                logger.warning(f"类别名称冲突: class_id={class_id}, " f"train='{global_classes_dict[class_id]}', val='{class_name}'")
        else:
            # val 中有新的 class_id，添加到全局字典
            global_classes_dict[class_id] = class_name

    # 处理 test 的类别
    if test_classes:
        for class_id, class_name in enumerate(test_classes):
            if class_id in global_classes_dict:
                # 检测冲突
                if global_classes_dict[class_id] != class_name:
                    conflicts.append(
                        {
                            "class_id": class_id,
                            "existing_name": global_classes_dict[class_id],
                            "test_name": class_name,
                        }
                    )
                    logger.warning(f"类别名称冲突: class_id={class_id}, " f"已有='{global_classes_dict[class_id]}', test='{class_name}'")
            else:
                # test 中有新的 class_id
                global_classes_dict[class_id] = class_name

    if not global_classes_dict:
        raise ValueError(mlops_message_for_active_language("error.dataset_classes_all_empty"))

    if conflicts:
        conflict_messages = []
        for conflict in conflicts:
            class_id = conflict["class_id"]
            expected_name = conflict.get("train_name") or conflict.get("existing_name")
            actual_name = conflict.get("val_name") or conflict.get("test_name")
            conflict_messages.append(f"class_id={class_id}: expected='{expected_name}', actual='{actual_name}'")

        raise ValueError(
            mlops_message_for_active_language(
                "error.dataset_class_name_conflict",
                detail="; ".join(conflict_messages),
            )
        )

    # 3. 按 class_id 排序，构建全局类别列表
    # 处理可能的 class_id 不连续情况（如 COCO 删除了某些类别）
    max_class_id = max(global_classes_dict.keys())
    global_classes = []

    for i in range(max_class_id + 1):
        if i in global_classes_dict:
            global_classes.append(global_classes_dict[i])
        else:
            # class_id 不连续，填充占位符
            placeholder = f"unused_class_{i}"
            global_classes.append(placeholder)
            logger.warning(f"class_id={i} 在所有数据集中都不存在，填充为 '{placeholder}'")

    # 4. 构建恒等映射 {0: 0, 1: 1, ..., N: N}
    # 由于不再进行稀疏→密集转换，所有 class_id 保持不变
    num_classes = len(global_classes)
    identity_mapping = {i: i for i in range(num_classes)}

    train_mapping = identity_mapping.copy()
    val_mapping = identity_mapping.copy()
    test_mapping = identity_mapping.copy() if test_classes else {}

    # 5. 构建警告信息
    warnings = {
        "conflicts": conflicts,  # 类别名称冲突列表
    }

    # 6. 日志输出
    logger.info(f"类别合并完成: 全局类别总数={num_classes}")
    logger.info(f"全局classes: {global_classes}")
    logger.info("映射策略: 恒等映射（保持原始 class_id）")
    logger.info(f"映射示例: {dict(list(identity_mapping.items())[:5])}")

    return global_classes, train_mapping, val_mapping, test_mapping, warnings


def _load_models():
    from apps.mlops.models.object_detection import ObjectDetectionDatasetRelease, ObjectDetectionTrainData

    return ObjectDetectionDatasetRelease, ObjectDetectionTrainData


@shared_task(**IMAGE_PUBLISH_OPTIONS)
def publish_dataset_release_async(self, release_id, train_file_id, val_file_id, test_file_id):
    return publish_image_dataset(
        self,
        release_id,
        train_file_id,
        val_file_id,
        test_file_id,
        kind="object_detection",
        load_models=_load_models,
        build_layout=_build_yolo,
    )


def _build_yolo(root: Path, inputs):
    for name in inputs:
        (root / "images" / name).mkdir(parents=True)
        (root / "labels" / name).mkdir(parents=True)

    try:
        classes, train_mapping, val_mapping, test_mapping, _ = prepare_class_mappings(
            inputs["train"].metadata,
            inputs["val"].metadata,
            inputs["test"].metadata if inputs["test"] else None,
        )
    except ValueError as error:
        raise ValueError(f"准备class映射表失败: {error}") from error

    mappings = {"train": train_mapping, "val": val_mapping, "test": test_mapping}
    splits = {}
    for name, extracted, data in extract_splits(root, inputs):
        try:
            stats = _reorganize_yolo_data(
                extracted,
                root / "images" / name,
                root / "labels" / name,
                data.metadata,
                mappings[name],
                classes,
            )
        except ValueError as error:
            raise ValueError(f"{name} 数据处理失败: {error}") from error
        except Exception as error:
            raise ValueError(f"{name} 数据处理时发生未预期的错误: {error}") from error
        splits[name] = {"total": stats["total"], "classes": sorted(stats["classes"])}

    data_yaml = {
        "path": ".",
        "train": "images/train",
        "val": "images/val",
        "test": "images/test",
        "names": dict(enumerate(classes)),
    }
    with (root / "data.yaml").open("w", encoding="utf-8") as target:
        yaml.dump(data_yaml, target, allow_unicode=True, default_flow_style=False)
    return "YOLO", classes, splits


def _reorganize_yolo_data(
    extract_dir: Path,
    images_dir: Path,
    labels_dir: Path,
    metadata: dict,
    class_id_mapping: dict[int, int],
    global_classes: list[str],
) -> dict:
    """
    将原始数据重组为 YOLO 格式

    Args:
        extract_dir: 解压后的临时目录
        images_dir: 目标图片目录（images/split/）
        labels_dir: 目标标注目录（labels/split/）
        metadata: TrainData 的 metadata，格式：
            {
                "labels": {
                    "img1.jpg": [
                        {"class_id": 0, "x_center": 0.5, "y_center": 0.5, "width": 0.3, "height": 0.4},
                        ...
                    ]
                },
                "classes": ["cat", "dog", "person"],
                "statistics": {"total_images": 100, "total_annotations": 250}
            }
        class_id_mapping: 本地class_id → 全局class_id的映射表
        global_classes: 全局类别列表

    Returns:
        dict: 统计信息 {total, classes: set()}

    Raises:
        ValueError: 当 metadata 格式不正确时
    """
    import shutil

    classes_found = set()
    total = 0

    # 验证 metadata
    if not metadata:
        error_msg = "metadata 为空，无法重组 YOLO 数据"
        logger.error(error_msg)
        raise ValueError(error_msg)

    if not isinstance(metadata, dict):
        error_msg = f"metadata 必须是字典类型，实际类型: {type(metadata).__name__}"
        logger.error(error_msg)
        raise ValueError(error_msg)

    # 获取标签映射和类别列表
    labels_map = metadata.get("labels")
    classes = metadata.get("classes")

    if labels_map is None:
        error_msg = "metadata 中缺少必需字段 'labels'"
        logger.error(error_msg)
        raise ValueError(error_msg)

    if not isinstance(labels_map, dict):
        error_msg = f"metadata.labels 必须是字典类型，实际类型: {type(labels_map).__name__}"
        logger.error(error_msg)
        raise ValueError(error_msg)

    if classes is None:
        error_msg = "metadata 中缺少必需字段 'classes'"
        logger.error(error_msg)
        raise ValueError(error_msg)

    if not isinstance(classes, list):
        error_msg = f"metadata.classes 必须是列表类型，实际类型: {type(classes).__name__}"
        logger.error(error_msg)
        raise ValueError(error_msg)

    if not labels_map:
        logger.warning("metadata.labels 为空字典，没有标注数据")

    if not classes:
        logger.warning("metadata.classes 为空列表，没有类别信息")

    # 遍历所有图片文件
    image_extensions = [".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"]
    images_found = []

    for img_file in extract_dir.rglob("*"):
        if img_file.is_file() and img_file.suffix.lower() in image_extensions:
            images_found.append(img_file)

    if not images_found:
        error_msg = f"在解压目录 {extract_dir} 中未找到任何图片文件（支持格式: {', '.join(image_extensions)}）"
        logger.error(error_msg)
        raise ValueError(error_msg)

    logger.info(f"在解压目录中找到 {len(images_found)} 张图片")

    # 处理每张图片
    processed_count = 0
    skipped_count = 0
    annotation_count = 0

    for img_file in images_found:
        try:
            img_name = img_file.name

            # 复制图片到 images_dir
            target_img = images_dir / img_name
            shutil.copy2(img_file, target_img)
            processed_count += 1

            # 如果有标注信息，生成 YOLO 格式的 txt 文件
            if img_name in labels_map:
                annotations = labels_map[img_name]

                if not isinstance(annotations, list):
                    logger.warning(f"图片 '{img_name}' 的标注不是列表类型（{type(annotations).__name__}），跳过")
                    label_file = labels_dir / f"{img_file.stem}.txt"
                    label_file.touch()
                    continue

                label_file = labels_dir / f"{img_file.stem}.txt"

                with open(label_file, "w", encoding="utf-8") as f:
                    valid_annotations = 0
                    for idx, ann in enumerate(annotations):
                        try:
                            if not isinstance(ann, dict):
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注不是字典类型，跳过")
                                continue

                            # 提取标注字段
                            class_id = ann.get("class_id")
                            x_center = ann.get("x_center")
                            y_center = ann.get("y_center")
                            width = ann.get("width")
                            height = ann.get("height")

                            # 验证必需字段
                            if class_id is None:
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注缺少 class_id，跳过")
                                continue

                            if any(v is None for v in [x_center, y_center, width, height]):
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注缺少坐标字段，跳过")
                                continue

                            # 验证 class_id 范围
                            if not isinstance(class_id, int) or class_id < 0:
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注: class_id ({class_id}) 无效，跳过")
                                continue

                            if class_id >= len(global_classes):
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注: class_id ({class_id}) 超出全局类别范围 [0, {len(global_classes) - 1}]，跳过")
                                continue

                            # 应用class_id映射：本地→全局
                            local_class_id = class_id
                            if local_class_id not in class_id_mapping:
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注: class_id ({local_class_id}) 不在映射表中，跳过")
                                continue

                            global_class_id = class_id_mapping[local_class_id]

                            # 验证坐标范围（YOLO 格式要求 0-1）
                            coords = {
                                "x_center": x_center,
                                "y_center": y_center,
                                "width": width,
                                "height": height,
                            }
                            invalid_coords = [k for k, v in coords.items() if not isinstance(v, (int, float)) or v < 0 or v > 1]
                            if invalid_coords:
                                logger.warning(f"图片 '{img_name}' 的第 {idx + 1} 个标注: 坐标值 {invalid_coords} 超出范围 [0, 1]，跳过")
                                continue

                            # YOLO 格式：global_class_id x_center y_center width height
                            f.write(f"{global_class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}\n")
                            valid_annotations += 1
                            annotation_count += 1

                            # 记录类别（使用全局类别）
                            if global_class_id < len(global_classes):
                                classes_found.add(global_classes[global_class_id])

                        except Exception as e:
                            logger.error(
                                f"处理图片 '{img_name}' 的第 {idx + 1} 个标注时出错: {e}",
                                exc_info=True,
                            )
                            continue

                logger.debug(f"生成标注: {label_file.name} ({valid_annotations}/{len(annotations)} 个有效目标)")
            else:
                # 无标注时生成空文件（符合 YOLO 规范）
                label_file = labels_dir / f"{img_file.stem}.txt"
                label_file.touch()
                logger.debug(f"生成空标注: {label_file.name}")

            total += 1

        except Exception as e:
            logger.error(f"处理图片 '{img_file.name}' 时出错: {e}", exc_info=True)
            skipped_count += 1
            continue

    logger.info(f"数据重组完成: 成功处理 {processed_count} 张图片, 跳过 {skipped_count} 张, " f"生成 {annotation_count} 个标注框, 发现 {len(classes_found)} 个类别")

    if total == 0:
        error_msg = "没有成功处理任何图片"
        logger.error(error_msg)
        raise ValueError(error_msg)

    return {"total": total, "classes": classes_found}
