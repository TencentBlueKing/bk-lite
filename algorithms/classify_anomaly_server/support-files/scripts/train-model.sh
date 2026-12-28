#!/bin/bash
# 用法: train-model.sh [BUCKET_NAME] [DATASET_NAME] [CONFIG_NAME]
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAIN_SERVICE=classify_anomaly_server
DEFAULT_DATASET=anomaly_train_data.zip
MODEL_LABEL="异常检测"
SECRET_HINT="（不再使用脚本内置默认值）"
source "${SCRIPT_DIR}/../../../training_runtime/train.sh"
