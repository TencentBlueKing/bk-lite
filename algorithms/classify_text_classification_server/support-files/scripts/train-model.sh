#!/bin/bash
# 用法: train-model.sh [BUCKET_NAME] [DATASET_NAME] [CONFIG_NAME]
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAIN_SERVICE=classify_text_classification_server
DEFAULT_DATASET=text_classification_train_data.zip
MODEL_LABEL="文本分类"
SECRET_HINT=""
source "${SCRIPT_DIR}/../../../training_runtime/train.sh"
