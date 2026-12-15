"""MLOps 内置工具。

用已绑定的时序预测服务预测序列，或用已绑定的日志聚类发布记录归纳日志。
模型不心算外推，也不自己选择未绑定的服务。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

from apps.opspilot.metis.llm.tools.mlops.bindings import constructor_params
from apps.opspilot.metis.llm.tools.mlops.cluster import mlops_predict_log_clustering
from apps.opspilot.metis.llm.tools.mlops.predict import mlops_predict_timeseries

CONSTRUCTOR_PARAMS = constructor_params()

__all__ = [
    "CONSTRUCTOR_PARAMS",
    "mlops_predict_log_clustering",
    "mlops_predict_timeseries",
]
