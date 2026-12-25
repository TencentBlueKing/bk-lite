"""PELT changepoint 异常检测模型。"""

from __future__ import annotations

import hashlib
from importlib import import_module
from typing import Any, Optional

import mlflow
import numpy as np
import pandas as pd
from numpy.typing import NDArray
from loguru import logger

from ._event_search import EventSearch, TrialMetrics, label_array
from .base import BaseAnomalyModel, ModelRegistry
from .pelt_utils import (
    detect_changepoints,
    project_changepoints_to_point_labels,
    project_changepoints_to_point_scores,
)


@ModelRegistry.register("PELT")
class PELTModel(BaseAnomalyModel):
    """基于 ruptures PELT 的点级异常检测模型。"""

    def __init__(
        self,
        cost_model: str = "l2",
        pen: float = 10.0,
        min_size: int = 3,
        jump: int = 1,
        event_window: int = 1,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            cost_model=cost_model,
            pen=pen,
            min_size=min_size,
            jump=jump,
            event_window=event_window,
            **kwargs,
        )
        self.cost_model = str(cost_model)
        self.pen = float(pen)
        self.min_size = int(min_size)
        self.jump = int(jump)
        self.event_window = int(event_window)
        self.feature_names_: list[str] | None = None
        self.n_samples_train_: int | None = None
        self.hyperopt_history_: list[dict[str, float | int | str]] = []
        self._changepoint_cache_key: str | None = None
        self._changepoint_cache: list[int] | None = None

    def fit(
        self,
        train_data: pd.DataFrame,
        train_labels: pd.Series | NDArray[np.int_] | None = None,
        **kwargs: Any,
    ) -> "PELTModel":
        if not isinstance(train_data, pd.DataFrame):
            raise ValueError("train_data 必须是 pandas.DataFrame")
        if list(train_data.columns) != ["value"]:
            raise ValueError("PELTModel 训练数据必须只包含 value 列")

        self.feature_names_ = train_data.columns.tolist()
        self.n_samples_train_ = len(train_data)
        self.threshold_ = None
        self._changepoint_cache_key = None
        self._changepoint_cache = None
        self.is_fitted = True

        logger.info(
            f"PELT 模型训练完成: samples={self.n_samples_train_}"
        )
        return self

    def predict(self, X: pd.DataFrame) -> NDArray[np.int_]:
        self._check_fitted()
        self._validate_features(X)

        changepoints = self.get_changepoints(X)
        return project_changepoints_to_point_labels(
            length=len(X),
            changepoints=changepoints,
            event_window=self.event_window,
        )

    def predict_proba(self, X: pd.DataFrame) -> NDArray[np.float64]:
        self._check_fitted()
        self._validate_features(X)

        changepoints = self.get_changepoints(X)
        return project_changepoints_to_point_scores(
            length=len(X),
            changepoints=changepoints,
            event_window=self.event_window,
        )

    def get_changepoints(self, X: pd.DataFrame) -> list[int]:
        """返回输入序列对应的 changepoint 索引。"""
        self._check_fitted()
        self._validate_features(X)

        signal = X["value"].to_numpy(dtype=float)
        cache_key = self._build_changepoint_cache_key(signal)
        if self._changepoint_cache_key == cache_key and self._changepoint_cache is not None:
            return list(self._changepoint_cache)

        changepoints = detect_changepoints(
            signal,
            cost_model=self.cost_model,
            min_size=self.min_size,
            jump=self.jump,
            pen=self.pen,
        )
        self._changepoint_cache_key = cache_key
        self._changepoint_cache = list(changepoints)
        return list(changepoints)

    def evaluate_changepoints(
        self,
        X: pd.DataFrame,
        labels: NDArray[np.int_] | pd.Series,
        prefix: str = "",
    ) -> dict[str, float]:
        """计算 PELT 专属 changepoint / event-window 指标。"""
        changepoints = self.get_changepoints(X)
        labels_array = (
            labels.to_numpy(dtype=int)
            if isinstance(labels, pd.Series)
            else labels.astype(int, copy=False)
        )

        labeled_points = int(labels_array.sum())
        matched_changepoints = sum(
            1
            for changepoint in changepoints
            if labels_array[
                max(0, changepoint - self.event_window) : min(
                    len(labels_array), changepoint + self.event_window + 1
                )
            ].any()
        )

        if labeled_points > 0:
            covered_points = sum(
                1
                for idx, value in enumerate(labels_array)
                if value == 1
                and any(
                    abs(idx - changepoint) <= self.event_window
                    for changepoint in changepoints
                )
            )
            changepoint_recall = covered_points / labeled_points
        else:
            changepoint_recall = 0.0

        changepoint_precision = (
            matched_changepoints / len(changepoints) if changepoints else 0.0
        )
        changepoint_f1 = (
            float(
                2
                * changepoint_precision
                * changepoint_recall
                / (changepoint_precision + changepoint_recall)
            )
            if (changepoint_precision + changepoint_recall) > 0
            else 0.0
        )

        metrics = {
            "num_changepoints": float(len(changepoints)),
            "num_labeled_points": float(labeled_points),
            "changepoint_precision": float(changepoint_precision),
            "changepoint_recall": float(changepoint_recall),
            "changepoint_f1": changepoint_f1,
        }

        if prefix:
            return {f"{prefix}_{key}": value for key, value in metrics.items()}
        return metrics

    def _build_search_space(self, search_space_config: dict[str, Any]) -> dict[str, Any]:
        from hyperopt import hp
    
        jump_values = search_space_config.get("jump", [self.jump])
        return {
            "pen": hp.choice("pen", search_space_config["pen"]),
            "min_size": hp.choice("min_size", search_space_config["min_size"]),
            "jump": hp.choice("jump", jump_values),
        }
    
    def _decode_params(
        self, params_raw: dict[str, Any], search_space_config: dict[str, Any]
    ) -> dict[str, Any]:
        del search_space_config
        return {
            "pen": float(params_raw["pen"]),
            "min_size": int(params_raw["min_size"]),
            "jump": int(params_raw["jump"]),
        }
    
    def optimize_hyperparams(
        self,
        train_data: pd.DataFrame,
        val_data: pd.DataFrame,
        train_labels: NDArray[np.int_] | pd.Series,
        val_labels: NDArray[np.int_] | pd.Series,
        config: Any,
    ) -> dict[str, Any]:
        search = EventSearch("PELT", config)
        jump_values = search.space.get("jump", [self.jump])
        cost_model = config.cost_model or self.cost_model
        event_window = config.event_window if config.event_window is not None else self.event_window
        train_y = label_array(train_labels)
        val_y = label_array(val_labels)
        grid_size = len(search.space["pen"]) * len(search.space["min_size"]) * len(jump_values)
        logger.info(f"开始超参数优化 | model=PELT | max_evals={search.max_evals} | metric={search.metric}")
        self.hyperopt_history_ = []

        def evaluate(params: dict[str, Any]) -> TrialMetrics:
            candidate = PELTModel(**params, cost_model=cost_model, event_window=event_window)
            candidate.fit(train_data)
            # 即使按点级指标选参，也要在历史记录保留变点数。
            train_events = candidate.evaluate_changepoints(train_data, train_y)
            val_events = candidate.evaluate_changepoints(val_data, val_y)
            if search.metric in {"changepoint_precision", "changepoint_recall", "changepoint_f1"}:
                train, validation = train_events, val_events
                keys = ["changepoint_precision", "changepoint_recall", "changepoint_f1", "num_changepoints"]
                fallback = "changepoint_f1"
            else:
                train = candidate.evaluate(train_data, train_y)
                validation = candidate.evaluate(val_data, val_y)
                keys = ["precision", "recall", "f1", "auc", "num_changepoints"]
                fallback = "f1"
            return TrialMetrics(
                train=train,
                validation=validation,
                keys=keys,
                fallback=fallback,
                description=f"pen={params['pen']} | min_size={params['min_size']} | jump={params['jump']}",
                changepoints=(float(train_events.get("num_changepoints", 0.0)), float(val_events.get("num_changepoints", 0.0))),
            )

        best_params = search.run(self, evaluate, grid_size)
        self.pen = float(best_params["pen"])
        self.min_size = int(best_params["min_size"])
        self.jump = int(best_params["jump"])
        self.config.update(best_params)
        return best_params

    def save_mlflow(self, artifact_path: str = "model") -> None:
        self._check_fitted()

        if mlflow.active_run():
            mlflow.log_dict(
                {
                    "model_type": "PELT",
                    "cost_model": self.cost_model,
                    "pen": self.pen,
                    "min_size": self.min_size,
                    "jump": self.jump,
                    "event_window": self.event_window,
                    "score_semantics": "binary_window",
                    "supports_runtime_threshold": False,
                    "threshold_semantics": "legacy_compatibility_only",
                    "feature_names": self.feature_names_,
                    "n_samples_train": self.n_samples_train_,
                },
                "model_metadata.json",
            )

        pelt_wrapper_module = import_module(
            "classify_anomaly_server.training.models.pelt_wrapper"
        )
        PELTWrapper = pelt_wrapper_module.PELTWrapper

        wrapped_model = PELTWrapper(
            cost_model=self.cost_model,
            pen=self.pen,
            min_size=self.min_size,
            jump=self.jump,
            event_window=self.event_window,
        )

        import cloudpickle

        cloudpickle.dumps(wrapped_model)
        mlflow.pyfunc.log_model(
            artifact_path=artifact_path,
            python_model=wrapped_model,
        )

    def _build_changepoint_cache_key(self, signal: NDArray[np.float64]) -> str:
        hasher = hashlib.blake2b(digest_size=16)
        hasher.update(signal.tobytes())
        hasher.update(str(self.cost_model).encode())
        hasher.update(str(self.pen).encode())
        hasher.update(str(self.min_size).encode())
        hasher.update(str(self.jump).encode())
        hasher.update(str(self.event_window).encode())
        return hasher.hexdigest()

    def _validate_features(self, X: pd.DataFrame) -> None:
        if not isinstance(X, pd.DataFrame):
            raise ValueError("X 必须是 pandas.DataFrame")
        if self.feature_names_ is None or list(X.columns) != self.feature_names_:
            raise ValueError(
                f"特征列不匹配。期望: {self.feature_names_}, 实际: {list(X.columns)}"
            )
