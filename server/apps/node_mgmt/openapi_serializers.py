"""node 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIRequestSerializer, PageResponseSerializer, PaginatedRequestSerializer


class NodePageQuerySerializer(PaginatedRequestSerializer):
    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, help_text="每页数量，最多 500 条")
    keyword = serializers.CharField(required=False, default="", allow_blank=True, max_length=128, help_text="模糊匹配名称，节点也匹配 IP，安装包也匹配包对象与版本")


class NodeCloudRegionQuerySerializer(NodePageQuerySerializer):
    """云区域目录。组织身份只允许由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20}]


class NodeListQuerySerializer(NodePageQuerySerializer):
    """节点列表。组织身份只允许由网关注入。"""

    published_examples = [{"keyword": "web", "page": 1, "page_size": 20}]

    cloud_region_id = serializers.IntegerField(required=False, min_value=1, help_text="云区域 ID")


class NodeDetailQuerySerializer(OpenAPIRequestSerializer):
    """单个节点。组织身份只允许由网关注入。"""

    published_examples = [{"node_id": "node-a"}]

    node_id = serializers.CharField(max_length=100, help_text="节点 ID 字符串")


class NodePackageQuerySerializer(NodePageQuerySerializer):
    """安装控制器或采集器时选择安装包。只能查询。"""

    published_examples = [{"package_type": "collector", "os": "linux"}]

    package_type = serializers.ChoiceField(choices=("controller", "collector"), required=False, help_text="包类型，controller 为控制器，collector 为采集器")
    os = serializers.CharField(required=False, allow_blank=True, max_length=20, help_text="操作系统标识，例如 linux 或 windows")


class NodeInstallTargetSerializer(OpenAPIRequestSerializer):
    """远程安装控制器的一台目标主机。组织由令牌决定，不接受调用方指定。"""

    ip = serializers.CharField(max_length=100, help_text="目标主机 IP 地址")
    node_name = serializers.CharField(required=False, allow_blank=True, default="", max_length=200, help_text="节点显示名称，省略时使用空字符串")
    os = serializers.CharField(required=False, allow_blank=True, max_length=20, help_text="操作系统标识，例如 linux 或 windows")
    cpu_architecture = serializers.CharField(required=False, allow_blank=True, max_length=20, help_text="CPU 架构，例如 x86_64")
    port = serializers.IntegerField(required=False, min_value=1, max_value=65535, help_text="远程连接端口")
    username = serializers.CharField(required=False, allow_blank=True, default="", max_length=100, help_text="远程登录用户名")
    password = serializers.CharField(required=False, allow_blank=True, default="", max_length=4096, help_text="登录密码，仅用于建立连接，不回显")
    private_key = serializers.CharField(required=False, allow_blank=True, default="", max_length=20000, help_text="SSH 登录私钥，不回显")
    passphrase = serializers.CharField(required=False, allow_blank=True, default="", max_length=4096, help_text="SSH 私钥口令，不回显")
    node_id = serializers.CharField(required=False, allow_blank=True, max_length=100, help_text="节点 ID 字符串")
    winrm_scheme = serializers.ChoiceField(choices=("http", "https"), required=False, default="https", help_text="Windows 远程连接协议，默认 https")
    winrm_transport = serializers.ChoiceField(
        choices=("basic", "ntlm", "kerberos", "credssp"), required=False, default="ntlm", help_text="Windows 远程身份验证方法，默认 ntlm"
    )
    winrm_cert_validation = serializers.BooleanField(required=False, default=False, help_text="是否校验 Windows 远程服务端证书")


class NodeControllerInstallSerializer(OpenAPIRequestSerializer):
    """节点页远程安装控制器，返回任务号。"""

    published_examples = [
        {
            "cloud_region_id": 1,
            "work_node": "worker",
            "package_id": 1,
            "cpu_architecture": "x86_64",
            "nodes": [{"ip": "192.0.2.1", "os": "linux", "username": "operator", "private_key": "<SSH 私钥>"}],
        }
    ]

    cloud_region_id = serializers.IntegerField(min_value=1, help_text="云区域 ID")
    work_node = serializers.CharField(max_length=100, help_text="执行远程安装的工作节点标识")
    package_id = serializers.IntegerField(min_value=1, help_text="安装包 ID，从安装包列表获取")
    cpu_architecture = serializers.CharField(max_length=20, help_text="CPU 架构，例如 x86_64")
    nodes = NodeInstallTargetSerializer(many=True, allow_empty=False, help_text="目标主机列表，同一批次须使用相同操作系统")


class NodeInstallCommandSerializer(OpenAPIRequestSerializer):
    """节点页手动安装，返回在目标主机执行的命令。"""

    published_examples = [
        {"ip": "192.0.2.1", "node_id": "node-a", "os": "linux", "cpu_architecture": "x86_64", "package_id": 1, "cloud_region_id": 1}
    ]

    ip = serializers.CharField(max_length=100, help_text="目标主机 IP 地址")
    node_id = serializers.CharField(max_length=100, help_text="节点 ID 字符串")
    os = serializers.CharField(max_length=20, help_text="操作系统标识，例如 linux 或 windows")
    cpu_architecture = serializers.CharField(max_length=20, help_text="CPU 架构，例如 x86_64")
    package_id = serializers.IntegerField(min_value=1, help_text="安装包 ID，从安装包列表获取")
    cloud_region_id = serializers.IntegerField(min_value=1, help_text="云区域 ID")
    node_name = serializers.CharField(required=False, allow_blank=True, default="", max_length=200, help_text="节点显示名称，省略时使用空字符串")


class NodeInstallTaskQuerySerializer(OpenAPIRequestSerializer):
    """查看控制器或采集器安装进度。"""

    published_examples = [{"task_type": "controller", "task_id": 7}]

    pagination = "batch"
    task_type = serializers.ChoiceField(choices=("controller", "collector"), help_text="任务类型，controller 查询控制器，collector 查询采集器")
    task_id = serializers.IntegerField(min_value=1, help_text="安装接口返回的整数任务 ID")


class NodeCollectorInstallSerializer(OpenAPIRequestSerializer):
    """在已有节点上安装采集器，返回任务号。"""

    published_examples = [{"node_ids": ["node-a"], "package_id": 5}]

    package_id = serializers.IntegerField(min_value=1, help_text="安装包 ID，从安装包列表获取")
    node_ids = serializers.ListField(child=serializers.CharField(max_length=100), allow_empty=False, help_text="授权范围内的目标节点 ID 列表")


class NodeCollectorOperateSerializer(OpenAPIRequestSerializer):
    """操作本组织节点上的采集器。start/stop/restart 是进程操作；start_component/stop_component 才改暂不下发。"""

    published_examples = [{"collector_id": "telegraf", "node_ids": ["node-a"], "operation": "restart"}]

    node_ids = serializers.ListField(child=serializers.CharField(max_length=100), allow_empty=False, help_text="授权范围内的目标节点 ID 列表")
    collector_id = serializers.CharField(max_length=100, help_text="待操作的采集器标识")
    operation = serializers.ChoiceField(
        choices=("start", "restart", "stop", "start_component", "stop_component"),
        help_text="start、stop、restart 启动、停止、重启进程，start_component、stop_component 启用或停用组件下发",
    )


class NodeCollectorUninstallSerializer(OpenAPIRequestSerializer):
    """卸载本组织节点上的采集器。"""

    published_examples = [{"collector_id": "telegraf", "node_ids": ["node-a"]}]

    node_ids = serializers.ListField(child=serializers.CharField(max_length=100), allow_empty=False, help_text="授权范围内的目标节点 ID 列表")
    collector_id = serializers.CharField(max_length=100, help_text="待操作的采集器标识")


class NodeConfigurationBindSerializer(OpenAPIRequestSerializer):
    """把一条采集配置绑定到本组织节点并下发。"""

    published_examples = [{"node_ids": ["node-a"], "collector_configuration_id": "cfg-1"}]

    node_ids = serializers.ListField(child=serializers.CharField(max_length=100), allow_empty=False, help_text="授权范围内的目标节点 ID 列表")
    collector_configuration_id = serializers.CharField(max_length=100, help_text="需要绑定并下发的采集配置 ID")


class CloudRegionResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="云区域 ID")
    name = serializers.CharField(help_text="云区域名称")
    introduction = serializers.CharField(allow_blank=True, help_text="区域简介，未填写时为空字符串")


class CloudRegionPageResponseSerializer(PageResponseSerializer):
    published_examples = [{"page": 1, "page_size": 20, "count": 1, "items": [{"id": 1, "name": "默认区域", "introduction": ""}]}]

    items = CloudRegionResponseSerializer(many=True, help_text="本页云区域，按 ID 升序")


class CollectorResponseSerializer(serializers.Serializer):
    collector_id = serializers.CharField(help_text="采集器标识")
    collector_name = serializers.CharField(allow_null=True, allow_blank=True, help_text="采集器名称，无上报和目录记录时可能为空")
    status = serializers.IntegerField(help_text="状态码，0 正常、1 未知、2 报错、3 已停止、4 未启动、10 安装中、11 已安装未启动、12 安装失败")


class ControllerResponseSerializer(serializers.Serializer):
    component_id = serializers.CharField(help_text="控制器组件标识")
    version = serializers.CharField(help_text="已安装版本")
    upgradeable = serializers.BooleanField(help_text="是否可升级")


class NodeResponseSerializer(serializers.Serializer):
    published_examples = [
        {
            "id": "node-a",
            "name": "web-01",
            "ip": "192.0.2.1",
            "operating_system": "linux",
            "cpu_architecture": "x86_64",
            "cloud_region_id": 1,
            "node_type": "host",
            "install_method": "auto",
            "online": True,
            "collectors": [],
            "controllers": [{"component_id": "sidecar", "version": "1.2.3", "upgradeable": False}],
        }
    ]

    id = serializers.CharField(help_text="节点 ID 字符串")
    name = serializers.CharField(help_text="节点名称")
    ip = serializers.CharField(help_text="节点 IP 地址")
    operating_system = serializers.CharField(help_text="操作系统标识")
    cpu_architecture = serializers.CharField(allow_blank=True, help_text="CPU 架构，未上报时为空字符串")
    cloud_region_id = serializers.IntegerField(help_text="所属云区域 ID")
    node_type = serializers.CharField(help_text="节点类型")
    install_method = serializers.CharField(help_text="控制器安装方式")
    online = serializers.BooleanField(help_text="最近 60 秒内是否收到心跳")
    collectors = CollectorResponseSerializer(many=True, help_text="本节点托管的采集器及展示状态")
    controllers = ControllerResponseSerializer(many=True, help_text="本节点的控制器版本，按组件标识升序")


class NodePageResponseSerializer(PageResponseSerializer):
    published_examples = [{"page": 1, "page_size": 20, "count": 1, "items": NodeResponseSerializer.published_examples}]

    items = NodeResponseSerializer(many=True, help_text="本页节点，按名称和 ID 升序")


class PackageResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="安装包 ID")
    type = serializers.CharField(help_text="包类型，controller 为控制器，collector 为采集器")
    os = serializers.CharField(help_text="支持的操作系统")
    cpu_architecture = serializers.CharField(allow_blank=True, help_text="支持的 CPU 架构")
    object = serializers.CharField(help_text="安装包对应组件")
    version = serializers.CharField(help_text="安装包版本号")
    name = serializers.CharField(help_text="安装包名称")
    description = serializers.CharField(allow_blank=True, help_text="版本说明，未填写时为空字符串")


class PackagePageResponseSerializer(PageResponseSerializer):
    published_examples = [
        {
            "page": 1,
            "page_size": 20,
            "count": 1,
            "items": [
                {
                    "id": 5,
                    "type": "collector",
                    "os": "linux",
                    "cpu_architecture": "x86_64",
                    "object": "telegraf",
                    "version": "1.2.3",
                    "name": "telegraf",
                    "description": "",
                }
            ],
        }
    ]

    items = PackageResponseSerializer(many=True, help_text="本页已就绪的安装包，按 ID 降序")


class NodeTaskResponseSerializer(serializers.Serializer):
    published_examples = [{"task_id": 7}]

    task_id = serializers.IntegerField(help_text="已创建的任务 ID，受理不表示执行成功")


class InstallCommandResponseSerializer(serializers.Serializer):
    published_examples = [{"command": "<仅在目标主机执行的安装命令>"}]

    command = serializers.CharField(help_text="手动安装命令或 Windows 安装地址，含临时凭据，请勿记录或转发")


class InstallTargetResponseSerializer(serializers.Serializer):
    node_id = serializers.CharField(allow_blank=True, help_text="目标节点 ID，控制器尚未注册时可为空字符串")
    node_name = serializers.CharField(required=False, allow_blank=True, help_text="控制器任务返回的节点名")
    ip = serializers.CharField(required=False, help_text="控制器任务返回的目标 IP 地址")
    os = serializers.CharField(required=False, help_text="控制器任务返回的操作系统")
    status = serializers.CharField(allow_blank=True, help_text="该目标的任务状态，空字符串表示尚无状态")


class InstallProgressResponseSerializer(NodeTaskResponseSerializer):
    published_examples = [
        {
            "task_id": 7,
            "task_type": "controller",
            "items": [{"node_id": "node-a", "node_name": "web-01", "ip": "192.0.2.1", "os": "linux", "status": "waiting"}],
        }
    ]

    task_type = serializers.ChoiceField(choices=("controller", "collector"), help_text="任务类型，控制器或采集器")
    items = InstallTargetResponseSerializer(many=True, help_text="调用方有权查看的任务目标及各自状态")


class BoundNodesResponseSerializer(serializers.Serializer):
    published_examples = [{"node_ids": ["node-a"], "collector_configuration_id": "cfg-1"}]

    node_ids = serializers.ListField(child=serializers.CharField(), help_text="绑定成功的节点 ID 列表")
    collector_configuration_id = serializers.CharField(help_text="已绑定的采集配置 ID")
