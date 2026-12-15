"""生成应用拓扑演示数据（团队作用域），用于大图性能验证。

结构：应用系统 --contains--> 应用 --run--> 主机 --run--> 各类服务（前端/代理/网关/微服务/缓存/数据库/消息队列）。
默认规模约 300 节点 / 300 关系。全部走 CMDB 实例与关联服务，保证数据合法可被拓扑页展示。
"""

from django.core.management import BaseCommand

from apps.cmdb.services.instance import InstanceManage
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import cmdb_logger as logger

# 每个主机上运行的服务模型（映射 tiers：前端/代理/网关/微服务/缓存/数据库/消息队列 + 其余）
SERVICE_PLAN = [
    "nginx",  # 前端
    "haproxy",  # 代理
    "openresty",  # 网关
    "tomcat",  # 微服务
    "tomcat",  # 微服务
    "redis",  # 缓存
    "mysql",  # 数据库
    "kafka",  # 消息队列
    "memcached",  # 缓存
    "apache",
    "es",
]


class Command(BaseCommand):
    help = "生成应用拓扑演示数据（应用系统/应用/主机/中间件等），用于大图性能验证"

    def add_arguments(self, parser):
        parser.add_argument("--apps", type=int, default=12, help="应用数量（默认 12）")
        parser.add_argument("--hosts-per-app", type=int, default=2, help="每个应用的主机数（默认 2）")
        parser.add_argument("--team", type=int, default=1, help="组织ID（默认 1）")
        parser.add_argument("--operator", default="admin", help="操作人")
        parser.add_argument("--prefix", default="DEMO", help="实例名前缀")

    def handle(self, *args, **options):
        apps = max(1, int(options["apps"]))
        hosts_per_app = max(1, int(options["hosts_per_app"]))
        team = int(options["team"])
        operator = options["operator"]
        prefix = options["prefix"]
        org = [team]

        def create(model_id, info):
            return InstanceManage.instance_create(
                model_id,
                {**info, "organization": org},
                operator,
                allowed_org_ids=org,
                record_change=False,
                schedule_post_actions=False,
            )

        def link(src_uuid, dst_uuid, model_asst_id):
            InstanceManage.instance_association_create_by_uuid(
                src_inst_uuid=src_uuid,
                dst_inst_uuid=dst_uuid,
                model_asst_id=model_asst_id,
                operator=operator,
                allow_existing=True,
            )

        # 幂等：系统已存在则跳过
        try:
            system = create("system", {"inst_name": f"{prefix}-SYS", "system_code": f"{prefix}-SYS-001"})
        except BaseAppException as e:
            self.stdout.write(self.style.WARNING(f"演示系统可能已存在，跳过：{e}"))
            return

        errors = 0
        node_count = 1
        link_count = 0
        svc_seq = 0
        host_seq = 0
        system_uuid = system["inst_uuid"]

        for a in range(1, apps + 1):
            app = create("application", {"inst_name": f"{prefix}-APP-{a:02d}", "app_id": f"{prefix}APP{a:03d}"})
            node_count += 1
            link(system_uuid, app["inst_uuid"], "system_contains_application")
            link_count += 1
            for _ in range(hosts_per_app):
                host_seq += 1
                host = create(
                    "host",
                    {
                        "inst_name": f"{prefix}-HOST-{host_seq:03d}",
                        "ip_addr": f"10.10.{host_seq // 250}.{host_seq % 250 + 1}",
                        "cloud": "private",
                    },
                )
                node_count += 1
                link(app["inst_uuid"], host["inst_uuid"], "application_run_host")
                link_count += 1
                for model_id in SERVICE_PLAN:
                    svc_seq += 1
                    svc = create(model_id, {"inst_name": f"{prefix}-{model_id.upper()}-{svc_seq:04d}"})
                    node_count += 1
                    try:
                        link(host["inst_uuid"], svc["inst_uuid"], f"host_run_{model_id}")
                        link_count += 1
                    except BaseAppException as e:
                        errors += 1
                        logger.warning("[seed_app_topo_demo] link failed host->%s: %s", model_id, e)

        self.stdout.write(self.style.SUCCESS(f"演示数据已生成：节点≈{node_count}，关系≈{link_count}，错误={errors}，team={team}，prefix={prefix}"))
