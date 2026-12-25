"""EWMA 和 PELT 超参数搜索的可观测结果。"""

from types import SimpleNamespace
from unittest.mock import Mock

import mlflow
import numpy as np
import pandas as pd
import pytest

from classify_anomaly_server.training.models import EWMAModel, PELTModel


@pytest.mark.parametrize("model_type,metric", [(EWMAModel, "drift_f1"), (PELTModel, "changepoint_f1")])
@pytest.mark.parametrize("fail", [False, True])
def test_event_search_history_and_summary(monkeypatch, model_type, metric, fail):
    model = model_type()
    values = pd.DataFrame({"value": np.repeat([0.0, 3.0, 0.0], 10)})
    labels = pd.Series((values["value"] > 0).astype(int))
    if model_type is PELTModel:
        space = {"pen": [1.0], "min_size": [3]}
    else:
        space = {"alpha": [0.25], "scale_window": [4], "threshold": [1.0], "n_consecutive": [2]}
    config = SimpleNamespace(
        get_search_config=lambda: {"search_space": space, "metric": metric, "max_evals": 2},
        scale_method=None,
        severity_cap=None,
        cost_model=None,
        event_window=None,
        random_state=3,
    )
    summary, artifact = Mock(), Mock()
    monkeypatch.setattr(mlflow, "active_run", lambda: True)
    monkeypatch.setattr(mlflow, "log_metrics", summary)
    monkeypatch.setattr(mlflow, "log_metric", Mock())
    monkeypatch.setattr(mlflow, "log_param", Mock())
    monkeypatch.setattr(mlflow, "log_dict", artifact)
    if fail:
        monkeypatch.setattr(model_type, "fit", Mock(side_effect=ValueError("invalid trial")))

    best = model.optimize_hyperparams(values, values, labels, labels.to_numpy(), config)
    assert all(model.config[key] == value for key, value in best.items())
    assert [row["trial"] for row in model.hyperopt_history_] == [1, 2]
    assert summary.call_args.args[0]["hyperopt_summary/failed_evals"] == (2 if fail else 0)
    assert ("hyperopt_summary/mean_score" in summary.call_args.args[0]) == (not fail and model_type is EWMAModel)
    for row in model.hyperopt_history_:
        if fail:
            assert row["status"] == "failed" and row["error"] == "invalid trial"
        else:
            assert row[metric] == row["score"]
            assert row[f"train_{metric}"] == row["train_score"]
            assert ("num_changepoints" in row) == (model_type is PELTModel)

    name = "pelt" if model_type is PELTModel else "ewma"
    artifact.assert_called_once_with({"trial_history": model.hyperopt_history_}, f"{name}_hyperopt_history.json")
