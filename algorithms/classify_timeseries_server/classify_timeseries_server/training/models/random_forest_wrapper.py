"""保留已发布的 RandomForest MLflow 制品导入路径。"""

from ._tree_wrapper import TreeForecastWrapper


class RandomForestWrapper(TreeForecastWrapper):
    """RandomForest 的 MLflow 推理入口。"""
