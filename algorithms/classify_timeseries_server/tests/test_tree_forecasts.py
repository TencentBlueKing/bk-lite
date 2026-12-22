"""树模型的训练窗口、递归预测和 MLflow 加载契约。"""

import mlflow
import numpy as np
import pandas as pd
import pytest

from classify_timeseries_server.training.models import (
    GradientBoostingModel,
    GradientBoostingWrapper,
    ModelRegistry,
    RandomForestModel,
    RandomForestWrapper,
)


@pytest.fixture
def history():
    return pd.Series(np.arange(24, dtype=float), index=pd.date_range("2025-01-01", periods=24, freq="D"))


@pytest.mark.parametrize("kind,expected", [("RandomForest", 21), ("GradientBoosting", 17)])
def test_simple_fit_preserves_each_models_training_window(history, kind, expected):
    model = ModelRegistry.get(kind)(lag_features=3, n_estimators=2, use_feature_engineering=False)
    train, validation = history[:20], history[20:]
    assert model.fit(train, validation) is model
    if kind == "RandomForest":
        assert len(model.model.estimators_samples_[0]) == expected
    else:
        assert model.model.estimators_[0, 0].tree_.n_node_samples[0] == expected
    assert model.frequency == "D"
    assert model.last_train_data.equals(history)
    np.testing.assert_array_equal(model.last_train_values, train.values)
    assert len(model.predict(2)) == 2


@pytest.mark.parametrize(
    "model_type,wrapper_type",
    [(RandomForestModel, RandomForestWrapper), (GradientBoostingModel, GradientBoostingWrapper)],
)
def test_pyfunc_round_trip_and_recursive_input_validation(tmp_path, model_type, wrapper_type, history):
    model = model_type(lag_features=3, n_estimators=2, use_feature_engineering=False).fit(history)
    wrapper = wrapper_type(model.model, 3, False, None, "D")
    path = tmp_path / "model"
    mlflow.pyfunc.save_model(path=str(path), python_model=wrapper, pip_requirements=[])
    loaded = mlflow.pyfunc.load_model(str(path))
    assert type(loaded.unwrap_python_model()) is wrapper_type
    np.testing.assert_allclose(loaded.predict({"history": history, "steps": 3}), model.predict(3))
    with pytest.raises(ValueError, match="pandas.Series"):
        loaded.predict({"history": [], "steps": 3})
