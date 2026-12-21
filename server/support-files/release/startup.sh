# 读取 INSTALL_APPS 环境变量（初始化与运行期都要用）
INSTALL_APPS=${INSTALL_APPS:-""}

# 去除空白字符
INSTALL_APPS=$(echo "$INSTALL_APPS" | tr -d ' ')

# 多副本/滚动发布场景：迁移与数据初始化必须由唯一的 init 容器（或 Job）执行，
# 应用容器只负责起进程。否则 N 个副本会同时 migrate —— Django 的迁移没有全局
# 互斥锁，contenttypes/权限这类表的并发插入存在竞争。
# 默认 false，单容器一键部署的行为保持不变。
BK_SKIP_INIT=${BK_SKIP_INIT:-false}

if python3 -c "import numpy"; then
    :
else
    numpy_status=$?
    echo "NumPy 导入失败，停止启动；请检查 CPU 指令集是否满足当前 NumPy 构建基线" >&2
    exit "$numpy_status"
fi

if [ "$BK_SKIP_INIT" = "true" ]; then
    echo "BK_SKIP_INIT=true：跳过 migrate / createcachetable / batch_init；"
    echo "请确认已由独立 init 容器完成数据库迁移与批量初始化。"
else
    if python3 manage.py migrate; then
        :
    else
        migrate_status=$?
        echo "数据库迁移失败，停止启动；请修复迁移问题后重新启动容器" >&2
        exit "$migrate_status"
    fi
    python3 manage.py createcachetable django_cache

    # 使用统一的批量初始化命令，在单个 Python 进程中完成所有初始化
    # 大幅减少启动时间（从原来的多次 Python 进程启动优化为单次启动）
    echo "开始批量初始化..."
    if ! python3 manage.py batch_init --apps="$INSTALL_APPS"; then
        echo "批量初始化失败，停止启动"
        exit 1
    fi
fi

# collectstatic 产出的是本副本容器内的静态文件，属于运行期产物，不随 init 拆分。
python3 manage.py collectstatic --noinput

# 检查是否包含 opspilot 模块
opspilot_installed=false
workflow_installed=false
job_mgmt_installed=false
if [ -z "$INSTALL_APPS" ]; then
    # 空表示安装所有模块
    opspilot_installed=true
    workflow_installed=true
    job_mgmt_installed=true
else
    case ",$INSTALL_APPS," in
        *,opspilot,*) opspilot_installed=true ;;
    esac
    case ",$INSTALL_APPS," in
        *,workflow,*) workflow_installed=true ;;
    esac
    case ",$INSTALL_APPS," in
        *,job_mgmt,*) job_mgmt_installed=true ;;
    esac
fi

# 未安装 opspilot 时不拉起专用 worker；consumer.conf 是历史文件，一并清掉
SUPERVISOR_CONF_DIR=${SUPERVISOR_CONF_DIR:-/etc/supervisor/conf.d}
if [ "$opspilot_installed" = false ]; then
    echo "未安装 opspilot 模块，删除 opspilot 专用 supervisor 配置..."
    rm -f "$SUPERVISOR_CONF_DIR/consumer.conf"
    rm -f "$SUPERVISOR_CONF_DIR/opspilot_celery.conf"
    rm -f "$SUPERVISOR_CONF_DIR/opspilot_wecom_aibot_long_connection.conf"
    rm -f "$SUPERVISOR_CONF_DIR/opspilot_feishu_long_connection.conf"
fi

# 未安装作业模块时不拉起作业队列 worker。四池不消费 job 队列。
if [ "$job_mgmt_installed" = false ]; then
    echo "未安装 job_mgmt 模块，删除作业 Celery supervisor 配置..."
    rm -f "$SUPERVISOR_CONF_DIR/job_celery.conf"
fi

# 编排 Worker、触发调度和产物清理由同一配置管理，只在安装编排中心时运行。
if [ "$workflow_installed" = false ]; then
    echo "未安装 workflow 模块，删除编排中心 supervisor 配置..."
    rm -f "$SUPERVISOR_CONF_DIR/workflow_worker.conf"
fi


# 设置进程数量环境变量默认值
export APP_WORKERS=${APP_WORKERS:-8}
# 子进程回收：任务数或 RSS（KB）超限后退出，仅对 prefork 生效。Beat 不要设置这两项。
export CELERY_MAX_TASKS_PER_CHILD=${CELERY_MAX_TASKS_PER_CHILD:-200}
export CELERY_MAX_MEMORY_PER_CHILD=${CELERY_MAX_MEMORY_PER_CHILD:-512000}
export DASHBOARD_REPORT_RENDER_CONCURRENCY=${DASHBOARD_REPORT_RENDER_CONCURRENCY:-2}
export OPSPILOT_CELERY_CONCURRENCY=${OPSPILOT_CELERY_CONCURRENCY:-2}
export JOB_CELERY_CONCURRENCY=${JOB_CELERY_CONCURRENCY:-2}
export NATS_NUMPROCS=${NATS_NUMPROCS:-4}

# 校验时使用与专用消费者相同的已导出配置，避免 .env 与 shell 默认值造成预算偏差。
export INSTALL_APPS
# 纯本地容量配置校验；避免错误配置启动无界消费者，不访问外部服务。
python3 -m apps.core.celery_runtime.launcher --supervisor "$SUPERVISOR_CONF_DIR/celery.conf" || exit 1
rm -f "$SUPERVISOR_CONF_DIR/beat.conf"

echo "进程配置:"
echo "  APP_WORKERS=$APP_WORKERS"
python3 -m apps.core.celery_runtime.launcher --check || exit 1
echo "  CELERY_MAX_TASKS_PER_CHILD=$CELERY_MAX_TASKS_PER_CHILD"
echo "  CELERY_MAX_MEMORY_PER_CHILD=$CELERY_MAX_MEMORY_PER_CHILD"
echo "  DASHBOARD_REPORT_RENDER_CONCURRENCY=$DASHBOARD_REPORT_RENDER_CONCURRENCY"
echo "  OPSPILOT_CELERY_CONCURRENCY=$OPSPILOT_CELERY_CONCURRENCY"
echo "  JOB_CELERY_CONCURRENCY=$JOB_CELERY_CONCURRENCY"
echo "  NATS_NUMPROCS=$NATS_NUMPROCS"

supervisord -n
