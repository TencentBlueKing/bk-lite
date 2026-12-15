from django.core.management.base import BaseCommand

from apps.mlops.services.builtin_log_clustering import ensure_builtin_log_clustering_records


class Command(BaseCommand):
    help = "在预置容器已部署时，幂等写入内置日志聚类训练任务和发布记录"

    def handle(self, *args, **options):
        result = ensure_builtin_log_clustering_records()
        if result["skipped"]:
            self.stdout.write("未配置预置服务地址，跳过内置日志聚类记录")
            return
        self.stdout.write("预置日志聚类记录已对齐：" f"新建训练任务 {result['created_train_jobs']}，新建发布 {result['created_servings']}")
