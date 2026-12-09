### 说明
采集 Kubernetes 集群的核心对象（节点、命名空间、工作负载、Pod），标准化同步至 CMDB。

> 此类与其他插件不同：**无需填写用户名/密码**。数据来源于目标集群内部署的 K8S 采集器（kube-state-metrics + 指标上报），由采集器把指标上报后同步到 CMDB。

### 操作入口与执行位置
本插件提供页面内的 **引导式接入向导**，无需你手写部署清单：

1. 在 CMDB Web 页面：进入“CMDB → 管理 → 自动发现 → 采集 → 专业采集”，选择 **K8S 集群** 插件后进入引导式接入向导。
2. 向导会生成一条带 token 的安装命令，复制该命令在目标集群内执行（部署 kube-state-metrics 与指标上报组件）。
3. 执行后向导自动轮询验证上报是否成功；`cluster_name` 由向导/部署参数设置，需与所选集群实例一致。

### 操作步骤
#### 步骤 1：进入向导并执行安装命令
在插件页面选择 K8S 集群后进入引导式接入向导，复制向导生成的、带 token 的安装命令，在目标集群内执行，部署 kube-state-metrics 与指标上报组件。`cluster_name` 由向导/部署参数设置。

#### 步骤 2：等待向导验证上报
执行安装命令后，向导会自动轮询验证指标上报是否成功；同时确认所选 CMDB K8S 集群实例的标识与 `cluster_name` 一致（`collector_cluster_id` 用于关联上报数据）。

#### 步骤 3：验证结果
- 保存并执行后，在任务详情查看 `新增 / 更新 / 删除` 摘要；在 CMDB 中应能查询到该集群下的节点、命名空间、工作负载、Pod 实例。
- 若清单为空，多为采集器未正常上报、集群标识与实例不一致，或 ServiceAccount 权限不足，核对后重采。

### 接入说明
本插件无需用户名/密码凭据，接入要点如下：
- 接入命令由页面引导式向导生成（带 token），复制后在目标集群内执行即可部署采集组件，无需手写部署清单。
- 集群标识：`cluster_name` 由向导/部署参数设置，需与所选 CMDB K8S 集群实例保持一致，`collector_cluster_id` 用于关联上报数据。
- 采集器需在目标集群内运行，并能正常向平台上报指标。

### 前置要求 / 权限
1. 集群内已部署 K8S 采集器（kube-state-metrics + 指标上报），且可访问 kube-state-metrics 指标。
2. 采集器使用的 ServiceAccount 需具备相应 ClusterRole，对以下资源拥有 `get` / `list` / `watch` 权限：
   `pods`、`nodes`、`namespaces`、`deployments`、`daemonsets`、`statefulsets`、`jobs`、`cronjobs`、`replicasets`。

### 采集内容（字段字典）
**节点（k8s_node）**

| Key 名称 | 含义 |
| :--- | :--- |
| name | 节点名称 |
| ip_addr | 节点 IP |
| os_version | 操作系统版本 |
| kernel_version | 内核版本 |
| kubelet_version | Kubelet 版本 |
| container_runtime_version | 容器运行时版本 |
| pod_cidr | 节点 Pod CIDR |
| cpu | CPU 总量 |
| memory | 内存总量 |
| storage | 存储容量 |
| role | 节点角色 |
| tag | 节点 Label，覆盖写入模型标签字段。key 经过 kube-state-metrics 清洗，见下文「标签同步」 |

**Pod（k8s_pod）**

| Key 名称 | 含义 |
| :--- | :--- |
| name | Pod 名称 |
| ip_addr | Pod IP |
| namespace | 所属命名空间 |
| node | 调度节点 |
| created_by_kind | 上游控制器类型 |
| created_by_name | 上游控制器名称 |
| limit_cpu | CPU Limit |
| limit_memory | 内存 Limit |
| request_cpu | CPU Request |
| request_memory | 内存 Request |
| tag | Pod Label，覆盖写入模型标签字段。key 经过 kube-state-metrics 清洗，见下文「标签同步」 |

**工作负载（k8s_workload）**

| Key 名称 | 含义 |
| :--- | :--- |
| name | 工作负载名称 |
| workload_type | 工作负载类型（deployment / daemonset / statefulset / job / cronjob / replicaset） |
| replicas | 副本数 |
| labels | Pod 模板标签（来自 last-applied-configuration，保留 Kubernetes 原 key） |
| tag | 工作负载自身 Label，覆盖写入模型标签字段。key 经过 kube-state-metrics 清洗，与 `labels` 不是同一份数据 |

**命名空间（k8s_namespace）**

| Key 名称 | 含义 |
| :--- | :--- |
| name | 命名空间名称 |
| tag | 命名空间 Label，覆盖写入模型标签字段。key 经过 kube-state-metrics 清洗，见下文「标签同步」 |

### 标签同步
`k8s_namespace` / `k8s_workload` / `k8s_pod` / `k8s_node` 的 `tag` 来自 kube-state-metrics 的 `kube_*_labels` 指标，覆盖写入 CMDB 标签字段。`k8s_cluster` 不同步 tag。

kube-state-metrics 要把 Label 挂到 Prometheus 指标上，会把 key 里 Prometheus 不允许的字符（`.`、`/`、`-` 等）换成 `_`。CMDB 存的是清洗后的 key，不是 Kubernetes 原 Label 名。例如集群上的 `app.kubernetes.io/name=web`，落到 tag 是 `app_kubernetes_io_name:web`。在 CMDB 里按原 Label 过滤会找不到，要用洗过的 key。`.` `/` `-` 都会变成 `_`，无法还原。

工作负载上另有字符串字段 `labels`：那是 last-applied-configuration 里的 **Pod 模板** 标签，保留原始 key（`app.kubernetes.io/name=web`），和 `tag`（对象自身 Label、清洗后的 key）不是同一份数据。

覆盖规则与云资源采集相同：
- 这次采到了 `*_labels` 样本：用当前 Label 整表覆盖 tag；对象上已经没有 Label 时写成空列表，会清空 CMDB 里已有 tag。
- 这次没有对应 `*_labels` 样本：不写 tag，保留已有值。
- 命名空间的身份指标就是 `kube_namespace_labels`，所以每次采集都会带 tag（没有 Label 就是空列表）。
- 页面上改过的 tag，下次采集仍会按上面规则覆盖。
- 单实例最多 50 对，超出截断。key/value 里的冒号、百分号会编码（`:` → `%3A`）。

**关联关系**
- `namespace belong cluster`：命名空间归属集群。
- `node group cluster`：节点归属集群。
- `workload belong namespace`：工作负载归属命名空间。
- `pod run node`：Pod 运行在节点上。
- `pod group workload`：Pod 归属工作负载。
