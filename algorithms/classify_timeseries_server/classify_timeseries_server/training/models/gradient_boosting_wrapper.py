"""保留已发布的 GradientBoosting MLflow 制品导入路径。"""

from ._tree_wrapper import TreeForecastWrapper


class GradientBoostingWrapper(TreeForecastWrapper):
    """GradientBoosting 的 MLflow 推理入口。"""
