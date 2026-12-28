"""EWMA 和 PELT 的单次 Hyperopt 搜索，状态不写入推理制品。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import mlflow
import numpy as np
import pandas as pd
from loguru import logger
from numpy.typing import NDArray

from ..mlflow_utils import MLFlowUtils

if TYPE_CHECKING:
    from ..config.loader import TrainingConfig
    from .ewma_model import EWMAModel
    from .pelt_model import PELTModel


def label_array(labels: pd.Series | NDArray[np.int_]) -> NDArray[np.int_]:
    if isinstance(labels, pd.Series):
        return labels.to_numpy(dtype=int)
    return labels.astype(int, copy=False)


@dataclass(frozen=True)
class TrialMetrics:
    train: dict[str, float]
    validation: dict[str, float]
    keys: list[str]
    fallback: str
    description: str
    changepoints: tuple[float, float] | None = None


class EventSearch:
    """按验证集分数选择参数，同时保留训练集对照与每轮失败信息。"""

    def __init__(self, name: Literal["EWMA", "PELT"], config: TrainingConfig) -> None:
        search = config.get_search_config()
        self.name = name
        self.config = config
        self.space = search["search_space"]
        self.max_evals = int(search.get("max_evals", 1))
        self.metric = search["metric"]
        early_stop = search.get("early_stopping", {})
        self.early_stop = bool(early_stop.get("enabled", True))
        self.patience = int(early_stop.get("patience", 10))
        self.step = 0
        self.failed = 0
        self.best_score = float("-inf")

    def run(
        self, model: EWMAModel | PELTModel, evaluate: Callable[[dict[str, Any]], TrialMetrics], grid_size: int
    ) -> dict[str, Any]:
        from hyperopt import STATUS_OK, Trials, fmin, space_eval, tpe
        from hyperopt.early_stop import no_progress_loss

        if self.early_stop:
            logger.info(f"早停机制: 启用 (patience={self.patience})")
        history = model.hyperopt_history_
        space = model._build_search_space(self.space)
        trials = Trials()

        def objective(raw: dict[str, Any]) -> dict[str, Any]:
            self.step += 1
            params = None
            try:
                params = model._decode_params(raw, self.space)
                score = self._record_score(history, params, evaluate(params))
                return {"loss": -score, "status": STATUS_OK}
            except Exception as exc:
                self.failed += 1
                message = str(exc)[:150]
                history.append(
                    {
                        "trial": self.step,
                        "metric": str(self.metric),
                        "status": "failed",
                        "error": message,
                        **(params or {}),
                    }
                )
                logger.error(f"{self.name} trial [{self.step}/{self.max_evals}] FAILED | error={message}")
                if mlflow.active_run():
                    mlflow.log_metric("hyperopt/success", 0.0, step=self.step)
                    mlflow.log_param(f"trial_{self.step}_error", message)
                return {"loss": float("inf"), "status": STATUS_OK}

        best = fmin(
            fn=objective,
            space=space,
            algo=tpe.suggest,
            max_evals=self.max_evals,
            trials=trials,
            early_stop_fn=no_progress_loss(self.patience) if self.early_stop else None,
            rstate=np.random.default_rng(self.config.random_state),
            verbose=False,
        )
        params = model._decode_params(space_eval(space, best), self.space)
        if (
            self.name == "PELT"
            and history
            and all(float(row.get("num_changepoints", 0.0)) == 0.0 for row in history if row.get("status") == "ok")
        ):
            logger.warning("PELT 超参数搜索未检测到任何 changepoint: all trials produced num_changepoints=0")
        if mlflow.active_run():
            self._log_summary(trials.trials, grid_size, params, history)
        return params

    def _record_score(self, history: list, params: dict, metrics: TrialMetrics) -> float:
        score = float(metrics.validation.get(self.metric, metrics.validation[metrics.fallback]))
        train_score = float(metrics.train.get(self.metric, metrics.train[metrics.fallback]))
        gap = train_score - score

        def selected(source: dict, value: float, count: float | None) -> dict:
            if count is not None:
                source = MLFlowUtils.filter_numeric_metrics(source)
                source["num_changepoints"] = count
            result = MLFlowUtils.filter_numeric_metrics(source, metrics.keys)
            result.setdefault(str(self.metric), value)
            return result

        train_count, val_count = metrics.changepoints or (None, None)
        train = selected(metrics.train, train_score, train_count)
        validation = selected(metrics.validation, score, val_count)
        history.append(
            {
                "trial": self.step,
                "metric": str(self.metric),
                "score": score,
                "train_score": train_score,
                "generalization_gap": gap,
                **params,
                "status": "ok",
                **validation,
                **{f"train_{key}": value for key, value in train.items()},
            }
        )
        logger.debug(
            f"{self.name} trial [{self.step}/{self.max_evals}] | {metrics.description} | train_metrics: "
            f"{MLFlowUtils.format_metrics_for_log(train, metrics.keys)} | "
            f"val_metrics: {MLFlowUtils.format_metrics_for_log(validation, metrics.keys)} | generalization_gap={gap:.4f}"
        )
        if mlflow.active_run():
            MLFlowUtils.log_metrics_batch(train, prefix="hyperopt/train_", step=self.step)
            MLFlowUtils.log_metrics_batch(validation, prefix="hyperopt/val_", step=self.step)
            mlflow.log_metric("hyperopt/generalization_gap", gap, step=self.step)
            mlflow.log_metric("hyperopt/trial_score", score, step=self.step)
            mlflow.log_metric("hyperopt/success", 1.0, step=self.step)
        if score > self.best_score:
            self.best_score = score
            if self.name == "EWMA":
                logger.info(f"  ✓ 发现更优参数! [{self.step}/{self.max_evals}] {self.metric}={score:.4f}")
            if mlflow.active_run():
                mlflow.log_metric("hyperopt/best_so_far", score, step=self.step)
        return score

    def _log_summary(self, trials: list, grid_size: int, best: dict, history: list) -> None:
        scores = [
            -trial["result"]["loss"]
            for trial in trials
            if trial["result"]["status"] == "ok" and trial["result"]["loss"] != float("inf")
        ]
        actual = len(trials)
        summary = {
            "hyperopt_summary/total_evals": float(self.max_evals),
            "hyperopt_summary/actual_evals": float(actual),
            "hyperopt_summary/grid_total_evals": float(grid_size),
            "hyperopt_summary/successful_evals": float(len(scores)),
            "hyperopt_summary/failed_evals": float(self.failed),
            "hyperopt_summary/success_rate": len(scores) / actual * 100 if actual else 0.0,
            "hyperopt_summary/best_score": self.best_score,
        }
        if self.early_stop:
            summary["hyperopt_summary/early_stop_enabled"] = 1.0
            summary["hyperopt_summary/early_stopped"] = float(actual < self.max_evals)
            summary["hyperopt_summary/patience_used"] = float(self.patience)
            if actual < self.max_evals:
                summary["hyperopt_summary/time_saved_pct"] = (self.max_evals - actual) / self.max_evals * 100
        if self.name == "EWMA" and scores:
            summary.update(
                {
                    "hyperopt_summary/worst_score": min(scores),
                    "hyperopt_summary/mean_score": float(np.mean(scores)),
                    "hyperopt_summary/median_score": float(np.median(scores)),
                    "hyperopt_summary/std_score": float(np.std(scores)),
                }
            )
        mlflow.log_metrics(summary)
        logger.info(
            f"{self.name} Hyperopt summary | trials={actual}/{self.max_evals} | "
            f"best_{self.metric}={self.best_score:.4f} | best_params={best}"
        )
        mlflow.log_dict({"trial_history": history}, f"{self.name.lower()}_hyperopt_history.json")
