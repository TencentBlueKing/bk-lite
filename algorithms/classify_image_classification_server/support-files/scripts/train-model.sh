#!/bin/bash
# 用法: train-model.sh [BUCKET_NAME] [DATASET_NAME] [CONFIG_NAME]
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAIN_SERVICE=classify_image_classification_server
DEFAULT_DATASET=image_classification_train_data.zip
MODEL_LABEL="图片分类"
SECRET_HINT=""
source "${SCRIPT_DIR}/../../../training_runtime/train.sh"
