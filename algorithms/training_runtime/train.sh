#!/bin/bash
# 由各服务入口加载。路径始终以调用服务的脚本目录为准。
DOWNLOAD_SCRIPT="${SCRIPT_DIR}/download_dataset.py"
DOWNLOAD_DIR="${DOWNLOAD_DIR:-${SCRIPT_DIR}/data/downloads}"
EXTRACT_DIR="${EXTRACT_DIR:-${SCRIPT_DIR}/data/datasets}"
CONFIG_DIR="${CONFIG_DIR:-${SCRIPT_DIR}/data/configs}"

MINIO_ENDPOINT="${MINIO_ENDPOINT:?必须设置 MINIO_ENDPOINT 环境变量}"
MINIO_ACCESS_KEY="${MINIO_ACCESS_KEY:?必须设置 MINIO_ACCESS_KEY 环境变量}"
MINIO_SECRET_KEY="${MINIO_SECRET_KEY:?必须设置 MINIO_SECRET_KEY 环境变量${SECRET_HINT}}"
MINIO_USE_HTTPS="${MINIO_USE_HTTPS:-0}"

MINIO_BUCKET="${1:-${MINIO_BUCKET:-datasets}}"
DATASET_NAME="${2:-${DATASET_NAME:-${DEFAULT_DATASET}}}"
CONFIG_NAME="$3"

MLFLOW_TRACKING_URI="${MLFLOW_TRACKING_URI:?必须设置 MLFLOW_TRACKING_URI 环境变量}"

function log_info() {
    echo "[INFO] $(date '+%Y-%m-%d %H:%M:%S') - $1"
}

function log_error() {
    echo "[ERROR] $(date '+%Y-%m-%d %H:%M:%S') - $1" >&2
}

function check_command() {
    if ! command -v $1 &> /dev/null; then
        log_error "$1 未安装，请先安装"
        exit 1
    fi
}

log_info "检查必要的命令和文件是否存在..."

if [ ! -f "${DOWNLOAD_SCRIPT}" ]; then
    log_error "下载脚本不存在: ${DOWNLOAD_SCRIPT}"
    log_error "请确保 download_dataset.py 文件在 scripts 目录下"
    exit 1
fi

log_info "使用下载脚本: ${DOWNLOAD_SCRIPT}"

log_info "MinIO Endpoint: ${MINIO_ENDPOINT}"

export MINIO_ENDPOINT
export MINIO_ACCESS_KEY
export MINIO_SECRET_KEY
export MINIO_USE_HTTPS

check_command python
check_command unzip

log_info "创建必要的目录..."
mkdir -p "${DOWNLOAD_DIR}"
mkdir -p "${EXTRACT_DIR}"
mkdir -p "${CONFIG_DIR}"

log_info "从 MinIO 下载数据集: ${MINIO_BUCKET}/${DATASET_NAME}"
DATASET_FILE="${DOWNLOAD_DIR}/$(basename -- "${DATASET_NAME}")"

if python "${DOWNLOAD_SCRIPT}" \
    --bucket "${MINIO_BUCKET}" \
    --object-path "${DATASET_NAME}" \
    --output "${DATASET_FILE}"; then
    log_info "数据集下载成功: ${DATASET_FILE}"
else
    log_error "数据集下载失败"
    exit 1
fi

log_info "解压数据集到: ${EXTRACT_DIR}"
if unzip -o "${DATASET_FILE}" -d "${EXTRACT_DIR}"; then
    log_info "数据集解压成功"
else
    log_error "数据集解压失败"
    exit 1
fi

if [ -n "$3" ]; then
    # 用户指定了配置名称，从 MinIO 下载
    log_info "从 MinIO 下载配置文件: ${MINIO_BUCKET}/${CONFIG_NAME}"
    CONFIG_FILE="${CONFIG_DIR}/$(basename -- "${CONFIG_NAME}")"

    if python "${DOWNLOAD_SCRIPT}" \
        --bucket "${MINIO_BUCKET}" \
        --object-path "${CONFIG_NAME}" \
        --output "${CONFIG_FILE}"; then
        log_info "配置文件下载成功: ${CONFIG_FILE}"
    else
        log_error "配置文件下载失败"
        log_error "请确保 MinIO 中存在该配置文件"
        exit 1
    fi
else
    # 用户未指定，使用脚本同目录的本地默认配置
    CONFIG_FILE="${SCRIPT_DIR}/train.json"

    if [ -f "${CONFIG_FILE}" ]; then
        log_info "使用本地默认配置: ${CONFIG_FILE}"
    else
        log_error "本地默认配置不存在: ${CONFIG_FILE}"
        log_error "请确保脚本目录下存在 train.json 文件"
        exit 1
    fi
fi

log_info "开始训练${MODEL_LABEL}模型..."
log_info "数据集目录: ${EXTRACT_DIR}"
log_info "配置文件: ${CONFIG_FILE}"
log_info "MLflow Tracking URI: ${MLFLOW_TRACKING_URI}"

export MLFLOW_TRACKING_URI="${MLFLOW_TRACKING_URI}"

TRAIN_CMD=(
    "${TRAIN_SERVICE}" train
    --dataset-path "${EXTRACT_DIR}"
    --config "${CONFIG_FILE}"
)

log_info "执行训练命令: ${TRAIN_CMD[*]}"
"${TRAIN_CMD[@]}"
# set -e 直接传递训练失败的退出码，仅成功后清理下载文件。
log_info "模型训练成功！退出码: 0"
log_info "详细信息请查看 MLflow UI"

if [ "${CLEANUP_AFTER_TRAIN:-false}" = "true" ]; then
    log_info "清理下载的压缩包..."
    rm -f "${DATASET_FILE}"
fi
