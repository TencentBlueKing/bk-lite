#!/bin/bash
# 用法: train-model.sh [BUCKET_NAME] [DATASET_NAME] [CONFIG_NAME]
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAIN_SERVICE=classify_log_server
DEFAULT_DATASET=log_train_data.zip
MODEL_LABEL="日志聚类"
SECRET_HINT=""
source "${SCRIPT_DIR}/../../../training_runtime/train.sh"
