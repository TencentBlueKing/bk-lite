"""
图片分类相关的 Celery 任务
"""

from collections import defaultdict
from pathlib import Path

from celery import shared_task

from apps.core.logger import mlops_logger as logger
from apps.mlops.tasks.image_publication import IMAGE_PUBLISH_OPTIONS, extract_splits, publish_image_dataset


def _load_models():
    from apps.mlops.models.image_classification import ImageClassificationDatasetRelease, ImageClassificationTrainData

    return ImageClassificationDatasetRelease, ImageClassificationTrainData


@shared_task(**IMAGE_PUBLISH_OPTIONS)
def publish_dataset_release_async(self, release_id, train_file_id, val_file_id, test_file_id):
    return publish_image_dataset(
        self,
        release_id,
        train_file_id,
        val_file_id,
        test_file_id,
        kind="image_classification",
        load_models=_load_models,
        build_layout=_build_image_folder,
    )


def _build_image_folder(root: Path, inputs):
    classes = set()
    splits = {}
    for name, extracted, data in extract_splits(root, inputs, create_split_dirs=True):
        splits[name] = _reorganize_images(extracted, root / name, data.metadata)
        classes.update(splits[name]["classes"])
    return "ImageFolder", sorted(classes), splits


def _reorganize_images(extract_dir: Path, split_root: Path, metadata: dict) -> dict:
    """
    将扁平化的图片根据 metadata 重组为 ImageFolder 格式

    Args:
        extract_dir: 解压后的临时目录（扁平化的图片）
        split_root: 目标目录（ImageFolder 格式）
        metadata: TrainData 的 metadata，格式：
            {
                "labels": {"img1.jpg": "cat", "img2.jpg": "dog"},
                "classes": ["cat", "dog"],
                "statistics": {"class_distribution": {"cat": 10, "dog": 5}}
            }

    Returns:
        dict: 统计信息 {total, classes: {class_name: count}}
    """
    import shutil

    class_counts = defaultdict(int)
    total = 0

    if not metadata:
        logger.warning("metadata 为空，无法重组图片")
        return {"total": 0, "classes": {}}

    # 获取标签映射和类别列表
    labels = metadata.get("labels", {})
    classes = metadata.get("classes", [])

    if not labels:
        logger.warning("metadata 中没有 labels 字段，无法重组图片")
        return {"total": 0, "classes": {}}

    # 创建所有类别文件夹
    for class_name in classes:
        class_dir = split_root / class_name
        class_dir.mkdir(exist_ok=True)

    # 遍历所有图片文件，根据 labels 移动到对应类别文件夹
    for img_file in extract_dir.rglob("*"):
        if img_file.is_file() and img_file.suffix.lower() in [
            ".jpg",
            ".jpeg",
            ".png",
            ".bmp",
            ".gif",
            ".webp",
        ]:
            img_name = img_file.name

            # 从 labels 中查找该图片的类别
            if img_name in labels:
                class_name = labels[img_name]
                target_dir = split_root / class_name

                # 安全检查：防止目录遍历攻击
                try:
                    target_dir.resolve().relative_to(split_root.resolve())
                except ValueError:
                    logger.error(f"检测到非法路径: {class_name}")
                    continue

                target_dir.mkdir(exist_ok=True)

                # 移动文件
                target_file = target_dir / img_name
                shutil.copy2(img_file, target_file)

                class_counts[class_name] += 1
                total += 1

                logger.debug(f"移动图片: {img_name} -> {class_name}/")
            else:
                logger.warning(f"图片 {img_name} 在 metadata.labels 中未找到对应类别，跳过")

    return {"total": total, "classes": dict(class_counts)}
