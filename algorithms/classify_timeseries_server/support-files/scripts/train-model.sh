#!/bin/bash
# 用法: train-model.sh [BUCKET_NAME] [DATASET_NAME] [CONFIG_NAME]
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAIN_SERVICE=classify_timeseries_server
DEFAULT_DATASET=timeseries_train_data.zip
MODEL_LABEL="时间序列"
SECRET_HINT=""
source "${SCRIPT_DIR}/../../../training_runtime/train.sh"
