"""EWMA (Exponentially Weighted Moving Average) 异常检测模型

基于指数加权移动平均的单变量时序异常检测。
核心思想：计算 EWMA 基线，用滚动标准差缩放偏差，
当标准化绝对偏差超过阈值且连续 n_consecutive 个点时判定异常。

v1 scope：单变量（value 列），无方向输出，无特征工程。
"""

from __future__ import annotations

import hashlib
from importlib import import_module
from typing import Any, Dict, Optional

import mlflow
import numpy as np
import pandas as pd
from numpy.typing import NDArray
from loguru import logger

from ._event_search import EventSearch, TrialMetrics, label_array
from .base import BaseAnomalyModel, ModelRegistry


def _ewma_scores(
    values: NDArray[np.float64],
    alpha: float,
    scale_window: int,
) -> NDArray[np.float64]:
    """计算 EWMA 标准化绝对偏差分数。

    Args:
        values: 一维时序数值数组
        alpha: EWMA 平滑系数
        scale_window: 滚动标准差窗口大小

    Returns:
        标准化绝对偏差分数，值越大越异常
    """
    series = pd.Series(values, dtype=float)
    ewma_baseline = series.ewm(alpha=alpha, adjust=False).mean()
    deviation = series - ewma_baseline

    rolling_std = deviation.rolling(window=scale_window, min_periods=1).std()
    # 避免除零：用全局 std 的一个小分数兜底
    floor = float(deviation.std()) * 1e-6 if deviation.std() > 0 else 1e-12
    rolling_std = rolling_std.clip(lower=floor)

    scores = (deviation.abs() / rolling_std).to_numpy(dtype=float)
    # 前 scale_window 个点的 rolling_std 可能不稳定，用 0 填充 NaN
    scores = np.nan_to_num(scores, nan=0.0)
    return scores


def _apply_consecutive_filter(
    raw_labels: NDArray[np.int_],
    n_consecutive: int,
) -> NDArray[np.int_]:
    """仅保留连续 >= n_consecutive 个正标记的片段。

    Args:
        raw_labels: 二值标签数组
        n_consecutive: 最少连续异常点数

    Returns:
        过滤后的二值标签数组
    """
    if n_consecutive <= 1:
        return raw_labels.copy()

    result = np.zeros_like(raw_labels)
    n = len(raw_labels)
    i = 0
    while i < n:
        if raw_labels[i] == 1:
            j = i
            while j < n and raw_labels[j] == 1:
                j += 1
            if (j - i) >= n_consecutive:
                result[i:j] = 1
            i = j
        else:
            i += 1
    return result


def _labels_to_ranges(labels: NDArray[np.int_]) -> list[tuple[int, int]]:
    """将二值标签转换为连续正区间列表 [(start, end), ...]。"""
    ranges = []
    n = len(labels)
    i = 0
    while i < n:
        if labels[i] == 1:
            start = i
            while i < n and labels[i] == 1:
                i += 1
            ranges.append((start, i))
        else:
            i += 1
    return ranges


def _compute_drift_metrics(
    pred_labels: NDArray[np.int_],
    true_labels: NDArray[np.int_],
) -> Dict[str, float]:
    """计算基于区间一对一重叠的漂移精确率/召回率/F1。

    将预测和真实标签各自转换为连续正区间，
    按 IoU > 0（有重叠）进行一对一匹配（贪心），
    计算 drift_precision = matched_pred / total_pred,
    drift_recall = matched_true / total_true。
    """
    pred_ranges = _labels_to_ranges(pred_labels)
    true_ranges = _labels_to_ranges(true_labels)

    if not pred_ranges and not true_ranges:
        return {
            "drift_precision": 1.0,
            "drift_recall": 1.0,
            "drift_f1": 1.0,
            "num_pred_ranges": 0,
            "num_true_ranges": 0,
        }

    if not pred_ranges:
        return {
            "drift_precision": 0.0,
            "drift_recall": 0.0,
            "drift_f1": 0.0,
            "num_pred_ranges": 0,
            "num_true_ranges": len(true_ranges),
        }

    if not true_ranges:
        return {
            "drift_precision": 0.0,
            "drift_recall": 0.0,
            "drift_f1": 0.0,
            "num_pred_ranges": len(pred_ranges),
            "num_true_ranges": 0,
        }

    # 贪心一对一匹配：pred 区间与 true 区间有任何重叠即匹配
    matched_true = set()
    matched_pred = 0

    for ps, pe in pred_ranges:
        for idx, (ts, te) in enumerate(true_ranges):
            if idx in matched_true:
                continue
            # 检查重叠
            if ps < te and ts < pe:
                matched_pred += 1
                matched_true.add(idx)
                break

    drift_precision = matched_pred / len(pred_ranges) if pred_ranges else 0.0
    drift_recall = len(matched_true) / len(true_ranges) if true_ranges else 0.0
    drift_f1 = (
        float(2 * drift_precision * drift_recall / (drift_precision + drift_recall))
        if (drift_precision + drift_recall) > 0
        else 0.0
    )

    return {
        "drift_precision": drift_precision,
        "drift_recall": drift_recall,
        "drift_f1": drift_f1,
        "num_pred_ranges": len(pred_ranges),
        "num_true_ranges": len(true_ranges),
    }


@ModelRegistry.register("EWMA")
class EWMAModel(BaseAnomalyModel):
    """基于 EWMA 的单变量时序异常检测模型。

    分数语义：标准化绝对偏差（rolling_std 缩放），越大越异常。
    标签语义：score > threshold 且连续 >= n_consecutive 判定异常。
    """

    def __init__(
        self,
        alpha: float = 0.3,
        scale_window: int = 20,
        threshold: float = 3.0,
        n_consecutive: int = 3,
        scale_method: str = "rolling_std",
        severity_cap: float = 10.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            alpha=alpha,
            scale_window=scale_window,
            threshold=threshold,
            n_consecutive=n_consecutive,
            scale_method=scale_method,
            severity_cap=severity_cap,
            **kwargs,
        )
        self.alpha = float(alpha)
        self.scale_window = int(scale_window)
        self.threshold = float(threshold)
        self.n_consecutive = int(n_consecutive)
        self.scale_method = str(scale_method)
        self.severity_cap = float(severity_cap)
        self.feature_names_: list[str] | None = None
        self.n_samples_train_: int | None = None
        self.hyperopt_history_: list[dict[str, float | int | str]] = []

    def fit(
        self,
        train_data: pd.DataFrame,
        train_labels: pd.Series | NDArray[np.int_] | None = None,
        **kwargs: Any,
    ) -> "EWMAModel":
        """训练 EWMA 模型（记录训练元信息，EWMA 本身无状态拟合）。"""
        if not isinstance(train_data, pd.DataFrame):
            raise ValueError("train_data 必须是 pandas.DataFrame")
        if list(train_data.columns) != ["value"]:
            raise ValueError("EWMAModel 训练数据必须只包含 value 列")

        self.feature_names_ = train_data.columns.tolist()
        self.n_samples_train_ = len(train_data)
        self.threshold_ = self.threshold
        self.is_fitted = True

        logger.info(
            f"EWMA 模型训练完成: samples={self.n_samples_train_}, "
            f"alpha={self.alpha}, scale_window={self.scale_window}, "
            f"threshold={self.threshold}, n_consecutive={self.n_consecutive}"
        )
        return self

    def predict_proba(self, X: pd.DataFrame) -> NDArray[np.float64]:
        """返回标准化绝对偏差分数。"""
        self._check_fitted()
        self._validate_features(X)

        values = X["value"].to_numpy(dtype=float)
        return _ewma_scores(values, self.alpha, self.scale_window)

    def predict(self, X: pd.DataFrame) -> NDArray[np.int_]:
        """返回经 threshold + n_consecutive 过滤的二值标签。"""
        scores = self.predict_proba(X)
        raw_labels = (scores > self.threshold).astype(int)
        return _apply_consecutive_filter(raw_labels, self.n_consecutive)

    def evaluate_drifts(
        self,
        X: pd.DataFrame,
        labels: pd.Series | NDArray[np.int_],
        prefix: str = "",
    ) -> Dict[str, float]:
        """计算 EWMA 专属漂移段指标。"""
        pred_labels = self.predict(X)
        labels_array = (
            labels.to_numpy(dtype=int)
            if isinstance(labels, pd.Series)
            else labels.astype(int, copy=False)
        )

        metrics = _compute_drift_metrics(pred_labels, labels_array)

        if prefix:
            return {f"{prefix}_{k}": v for k, v in metrics.items()}
        return metrics

    def _build_search_space(self, search_space_config: Dict[str, Any]) -> Dict[str, Any]:
        from hyperopt import hp
    
        return {
            "alpha": hp.choice("alpha", search_space_config["alpha"]),
            "scale_window": hp.choice("scale_window", search_space_config["scale_window"]),
            "threshold": hp.choice("threshold", search_space_config["threshold"]),
            "n_consecutive": hp.choice("n_consecutive", search_space_config["n_consecutive"]),
        }
    
    def _decode_params(
        self, params_raw: Dict[str, Any], search_space_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        del search_space_config
        return {
            "alpha": float(params_raw["alpha"]),
            "scale_window": int(params_raw["scale_window"]),
            "threshold": float(params_raw["threshold"]),
            "n_consecutive": int(params_raw["n_consecutive"]),
        }
    
    def optimize_hyperparams(
        self,
        train_data: pd.DataFrame,
        val_data: pd.DataFrame,
        train_labels: pd.Series | NDArray[np.int_],
        val_labels: pd.Series | NDArray[np.int_],
        config: Any,
    ) -> Dict[str, Any]:
        search = EventSearch("EWMA", config)
        scale_method = config.scale_method or self.scale_method
        severity_cap = config.severity_cap if config.severity_cap is not None else self.severity_cap
        train_y = label_array(train_labels)
        val_y = label_array(val_labels)
        self.hyperopt_history_ = []
        grid_size = (
            len(search.space["alpha"])
            * len(search.space["scale_window"])
            * len(search.space["threshold"])
            * len(search.space["n_consecutive"])
        )
        logger.info(f"开始 EWMA 超参数优化 | max_evals={search.max_evals} | metric={search.metric}")

        def evaluate(params: dict[str, Any]) -> TrialMetrics:
            candidate = EWMAModel(**params, scale_method=scale_method, severity_cap=severity_cap)
            candidate.fit(train_data)
            if search.metric in {"drift_precision", "drift_recall", "drift_f1"}:
                score = candidate.evaluate_drifts
                keys = ["drift_precision", "drift_recall", "drift_f1"]
                fallback = "drift_f1"
            else:
                score = candidate.evaluate
                keys = ["precision", "recall", "f1", "auc"]
                fallback = "f1"
            return TrialMetrics(
                train=score(train_data, train_y),
                validation=score(val_data, val_y),
                keys=keys,
                fallback=fallback,
                description=(
                    f"alpha={params['alpha']} | sw={params['scale_window']} | "
                    f"thr={params['threshold']} | nc={params['n_consecutive']}"
                ),
            )

        best_params = search.run(self, evaluate, grid_size)
        self.alpha = float(best_params["alpha"])
        self.scale_window = int(best_params["scale_window"])
        self.threshold = float(best_params["threshold"])
        self.n_consecutive = int(best_params["n_consecutive"])
        self.config.update(best_params)
        return best_params

    def save_mlflow(self, artifact_path: str = "model") -> None:
        """保存模型到 MLflow。"""
        self._check_fitted()

        if mlflow.active_run():
            mlflow.log_dict(
                {
                    "model_type": "EWMA",
                    "alpha": self.alpha,
                    "scale_window": self.scale_window,
                    "threshold": self.threshold,
                    "n_consecutive": self.n_consecutive,
                    "scale_method": self.scale_method,
                    "severity_cap": self.severity_cap,
                    "score_semantics": "standardized_absolute_deviation",
                    "supports_runtime_threshold": True,
                    "feature_names": self.feature_names_,
                    "n_samples_train": self.n_samples_train_,
                },
                "model_metadata.json",
            )

        ewma_wrapper_module = import_module(
            "classify_anomaly_server.training.models.ewma_wrapper"
        )
        EWMAWrapper = ewma_wrapper_module.EWMAWrapper

        wrapped_model = EWMAWrapper(
            alpha=self.alpha,
            scale_window=self.scale_window,
            threshold=self.threshold,
            n_consecutive=self.n_consecutive,
            scale_method=self.scale_method,
            severity_cap=self.severity_cap,
        )

        import cloudpickle

        cloudpickle.dumps(wrapped_model)
        mlflow.pyfunc.log_model(
            artifact_path=artifact_path,
            python_model=wrapped_model,
        )

    def _validate_features(self, X: pd.DataFrame) -> None:
        if not isinstance(X, pd.DataFrame):
            raise ValueError("X 必须是 pandas.DataFrame")
        if self.feature_names_ is None or list(X.columns) != self.feature_names_:
            raise ValueError(
                f"特征列不匹配。期望: {self.feature_names_}, 实际: {list(X.columns)}"
            )
