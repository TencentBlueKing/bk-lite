"""同一时序服务中两种树模型的特征、递归预测和制品保存。"""

from abc import abstractmethod
from contextlib import suppress
from typing import Dict, Optional

import mlflow
import numpy as np
import pandas as pd
from loguru import logger

from .base import BaseTimeSeriesModel


class TreeForecastModel(BaseTimeSeriesModel):
    """保留各模型的训练窗口选择、回归器构造与评估策略。"""

    def _create_supervised_data(self, data: pd.Series) -> tuple:
        """将时间序列转换为监督学习数据

        Args:
            data: 时间序列数据

        Returns:
            (X, y): 特征矩阵和目标向量
        """
        values = data.values
        X, y = [], []

        for i in range(self.lag_features, len(values)):
            X.append(values[i - self.lag_features : i])
            y.append(values[i])

        return np.array(X), np.array(y)

    @staticmethod
    def _training_series(train_data: pd.Series, val_data: Optional[pd.Series], merge_val: bool) -> pd.Series:
        if merge_val and val_data is not None:
            combined_data = pd.concat([train_data, val_data])
            logger.info("训练模式: 合并训练集和验证集")
        else:
            combined_data = train_data
            if val_data is not None:
                logger.info("训练模式: 仅使用训练集（验证集用于评估）")
            else:
                logger.info("训练模式: 仅使用训练集（无验证集）")

        if not isinstance(combined_data, pd.Series):
            raise ValueError("train_data 必须是 pandas.Series")

        return combined_data

    def _training_features(
        self, combined_data: pd.Series, lag_data: pd.Series, *, log_details: bool, verbose: bool
    ) -> tuple:
        # 存储频率信息
        if isinstance(combined_data.index, pd.DatetimeIndex):
            try:
                self.frequency = pd.infer_freq(combined_data.index)
            except BaseException:
                self.frequency = None

        # 选择特征工程策略
        if self.use_feature_engineering:
            # 使用完整的特征工程
            from ..preprocessing.feature_engineering import TimeSeriesFeatureEngineer

            if not self.feature_engineering_config:
                raise ValueError("use_feature_engineering=true 但未提供 feature_engineering_config 配置")

            logger.info("使用完整的特征工程（配置驱动）...")
            fe_cfg = self.feature_engineering_config

            self.feature_engineer = TimeSeriesFeatureEngineer(
                lag_periods=fe_cfg["lag_periods"],
                rolling_windows=fe_cfg["rolling_windows"],
                rolling_features=fe_cfg["rolling_features"],
                use_temporal_features=fe_cfg["use_temporal_features"],
                use_cyclical_features=fe_cfg["use_cyclical_features"],
                use_diff_features=fe_cfg["use_diff_features"],
                diff_periods=fe_cfg.get("diff_periods", [1]),
                drop_na=True,
            )

            if verbose:
                logger.info(
                    f"特征工程配置: lag_periods={fe_cfg['lag_periods']}, "
                    f"rolling_windows={fe_cfg['rolling_windows']}, "
                    f"use_temporal={fe_cfg['use_temporal_features']}"
                )

            X_train, y_train = self.feature_engineer.fit_transform(combined_data)
            if verbose:
                logger.info(f"特征工程后样本: X={X_train.shape}, y={y_train.shape}")
                logger.info(f"生成 {len(self.feature_engineer.get_feature_names())} 个特征")

            # 保存特征名称
            self.feature_names_ = X_train.columns.tolist()

        else:
            # 使用简单的滞后窗口
            if verbose:
                logger.info(f"使用简单滞后窗口: lag={self.lag_features}")
            X_train, y_train = self._create_supervised_data(lag_data)
            if verbose:
                logger.info(f"监督学习样本: X={X_train.shape}, y={y_train.shape}")

        if mlflow.active_run():
            self._log_features(X_train, log_details)
        return X_train, y_train

    def _log_features(self, X_train, log_details: bool) -> None:
        # 旧任务允许参数重复写入失败，指标写入的异常仍须向上传递。
        with suppress(BaseException):
            mlflow.log_param("feature_engineering_enabled", bool(self.use_feature_engineering))
            if not self.use_feature_engineering:
                mlflow.log_param("feature_type", "simple_lag")
        feature_count = X_train.shape[1]
        mlflow.log_metric("model/n_features", feature_count)
        mlflow.log_metric("model/lag_features", self.lag_features)

        if not self.use_feature_engineering:
            logger.info(f"简单滞后特征信息已记录到MLflow: {feature_count} 个特征")
            return
        if log_details:
            with suppress(BaseException):
                mlflow.log_param("feature_lag_periods", str(list(range(1, self.lag_features + 1))))
                mlflow.log_param(
                    "feature_rolling_windows",
                    str([7, 14, 30] if self.lag_features >= 30 else [self.lag_features // 2]),
                )
                mlflow.log_param("feature_use_temporal", True)
                mlflow.log_param("feature_use_diff", True)

                feature_names_sample = self.feature_names_[:20]
                mlflow.log_param("feature_names_sample", str(feature_names_sample))
                mlflow.log_text("\n".join(self.feature_names_), "features/feature_names.txt")

        logger.info(f"特征工程信息已记录到MLflow: {feature_count} 个特征")

    def _fit_regressor(self, X_train, y_train, train_data: pd.Series, combined_data: pd.Series, verbose: bool):
        self.model.fit(X_train, y_train)
        if verbose:
            logger.info("模型训练完成")
        self.last_train_values = train_data.values[-max(self.lag_features, 50) :].copy()
        self.last_train_data = combined_data.copy()
        self.is_fitted = True
        feature_importance = self.model.feature_importances_
        logger.debug(f"特征重要性: {feature_importance[:5]}... (前5个)")
        return self

    def predict(self, steps: int) -> np.ndarray:
        """预测未来N步

        Args:
            steps: 预测步数

        Returns:
            预测结果数组

        Raises:
            RuntimeError: 模型未训练
        """
        self._check_fitted()

        if steps <= 0:
            raise ValueError(f"预测步数必须大于0，当前值: {steps}")

        logger.debug(f"预测未来 {steps} 步")

        if self.use_feature_engineering and self.feature_engineer:
            logger.info("使用特征工程的递归预测")
            return self._predict_with_feature_engineering(steps)
        logger.info("使用简单滞后窗口的递归预测")
        return self._predict_simple(steps)

    def _predict_simple(self, steps: int) -> np.ndarray:
        """简单滞后窗口预测"""
        predictions = []
        current_window = self.last_train_values.copy()

        for _ in range(steps):
            X = current_window[-self.lag_features :].reshape(1, -1)
            pred = self.model.predict(X)[0]
            predictions.append(pred)
            current_window = np.append(current_window[1:], pred)

        return np.array(predictions)

    def _predict_with_feature_engineering(self, steps: int) -> np.ndarray:
        """使用特征工程的递归预测"""
        if not hasattr(self, "last_train_data") or self.last_train_data is None:
            raise RuntimeError("last_train_data 未初始化，无法进行预测")

        history = self.last_train_data.copy()
        predictions = []

        for step in range(steps):
            try:
                X, _ = self.feature_engineer.transform(history)
            except Exception as e:
                logger.error(f"特征提取失败: {e}")
                logger.warning("回退到简单预测方法")
                return self._predict_simple(steps - step)

            if len(X) == 0:
                logger.warning(f"第 {step + 1} 步特征提取结果为空，停止预测")
                break

            last_features = X.iloc[-1:].copy()
            pred = self.model.predict(last_features)[0]
            predictions.append(pred)

            last_timestamp = history.index[-1]
            if isinstance(history.index, pd.DatetimeIndex):
                freq = history.index.freq
                if freq is None:
                    try:
                        freq = pd.infer_freq(history.index[-12:])
                    except BaseException:
                        freq = None

                if freq:
                    next_timestamp = last_timestamp + pd.tseries.frequencies.to_offset(freq)
                else:
                    avg_delta = history.index[-1] - history.index[-2]
                    next_timestamp = last_timestamp + avg_delta
            else:
                next_timestamp = last_timestamp + 1

            new_point = pd.Series([pred], index=[next_timestamp])
            history = pd.concat([history, new_point])

        return np.array(predictions)

    @staticmethod
    @abstractmethod
    def _search_defaults() -> Dict:
        """提供该回归器支持的参数顺序和默认搜索值。"""

    def _build_search_space(self, search_space_config: Dict) -> Dict:
        """按模型的固定参数顺序构建空间，显式配置只保留指定项。"""
        from hyperopt import hp

        defaults = self._search_defaults()
        choices = search_space_config or defaults
        return {key: hp.choice(key, choices[key]) for key in defaults if key in choices}

    def _log_search_features(self) -> None:
        logger.info("=" * 60)
        logger.info("特征工程配置（所有 trial 共享）:")
        if self.use_feature_engineering:
            fe_cfg = self.feature_engineering_config
            logger.info(f"  lag_periods: {fe_cfg['lag_periods']}")
            logger.info(f"  rolling_windows: {fe_cfg['rolling_windows']}")
            logger.info(f"  rolling_features: {fe_cfg['rolling_features']}")
            logger.info(f"  use_temporal_features: {fe_cfg['use_temporal_features']}")
            logger.info(f"  use_cyclical_features: {fe_cfg['use_cyclical_features']}")
            logger.info(f"  use_diff_features: {fe_cfg['use_diff_features']}")
        else:
            logger.info(f"  使用简单滞后窗口: lag={self.lag_features}")
        logger.info("=" * 60)

    def _tree_params(self, params_raw: Dict) -> Dict:
        decoded = {}
        for key, value in params_raw.items():
            if isinstance(value, np.integer):
                decoded[key] = int(value)
            elif isinstance(value, np.floating):
                decoded[key] = float(value)
            else:
                decoded[key] = value

        decoded["random_state"] = self.random_state
        decoded["use_feature_engineering"] = self.use_feature_engineering
        decoded["feature_engineering_config"] = self.feature_engineering_config

        return decoded

    def _log_tree_metadata(self, model_type: str, data_length: int) -> None:
        import sklearn

        try:
            import feature_engine

            fe_version = feature_engine.__version__
        except BaseException:
            fe_version = "unknown"

        metadata = {
            "model_type": model_type,
            "lag_features": self.lag_features,
            "use_feature_engineering": self.use_feature_engineering,
            "n_features": len(self.feature_names_) if self.feature_names_ else self.lag_features,
            "frequency": self.frequency,
            "data_length": data_length,
            "sklearn_version": sklearn.__version__,
            "feature_engine_version": fe_version,
        }

        try:
            mlflow.log_dict(metadata, "model_metadata.json")
            logger.info("✓ 元数据已记录")
        except Exception as e:
            logger.warning(f"元数据记录失败: {e}")

    def _check_feature_serialization(self) -> None:
        if self.use_feature_engineering and self.feature_engineer:
            logger.info("测试 feature_engineer 序列化...")
            try:
                import cloudpickle

                serialized = cloudpickle.dumps(self.feature_engineer)
                logger.info(f"✓ feature_engineer 序列化成功，大小: {len(serialized)} bytes")
                # 测试反序列化
                deserialized = cloudpickle.loads(serialized)
                logger.info(f"✓ feature_engineer 反序列化成功: {type(deserialized)}")
            except Exception as e:
                logger.error(f"✗ feature_engineer 序列化测试失败: {type(e).__name__}: {e}")
                import traceback

                logger.error(f"详细错误:\n{traceback.format_exc()}")
                raise RuntimeError(f"feature_engineer 不可序列化: {e}")

    def _create_wrapper(self, wrapper_type):
        wrapped_model = wrapper_type(
            model=self.model,
            lag_features=self.lag_features,
            use_feature_engineering=self.use_feature_engineering,
            feature_engineer=self.feature_engineer if self.use_feature_engineering else None,
            training_frequency=self.frequency,
            feature_names=self.feature_names_,
            feature_engineering_config=self.feature_engineering_config,
        )
        logger.info("✓ Wrapper 创建成功")

        # 测试 Wrapper 序列化
        logger.info("测试 Wrapper 序列化...")
        try:
            import cloudpickle

            serialized = cloudpickle.dumps(wrapped_model)
            logger.info(f"✓ Wrapper 序列化成功，大小: {len(serialized)} bytes")
        except Exception as e:
            logger.error(f"✗ Wrapper 序列化测试失败: {type(e).__name__}: {e}")
            import traceback

            logger.error(f"详细错误:\n{traceback.format_exc()}")
            raise RuntimeError(f"Wrapper 不可序列化: {e}")

        return wrapped_model

    @staticmethod
    def _log_wrapper(artifact_path: str, wrapped_model) -> None:
        mlflow.pyfunc.log_model(
            artifact_path=artifact_path,
            python_model=wrapped_model,
            signature=None,  # 设置为 None，支持灵活的字典输入
        )
        logger.info("✓ mlflow.pyfunc.log_model() 调用完成")

        # 验证模型是否真的保存了
        if mlflow.active_run():
            run_id = mlflow.active_run().info.run_id
            logger.info(f"验证模型文件是否存在 (Run ID: {run_id})...")
            try:
                # 尝试列出 artifacts
                client = mlflow.tracking.MlflowClient()
                artifacts = client.list_artifacts(run_id, artifact_path)
                if artifacts:
                    logger.info(f"✓ 发现 {len(artifacts)} 个 artifact 文件:")
                    for art in artifacts[:5]:  # 只显示前5个
                        logger.info(f"  - {art.path}")
                else:
                    logger.error(f"✗ artifact path '{artifact_path}' 下没有文件！")
                    raise RuntimeError(f"模型保存失败：artifact path '{artifact_path}' 为空")
            except Exception as e:
                logger.warning(f"无法验证 artifacts: {e}")

        logger.info(f"✓ 模型已保存到 MLflow: {artifact_path}")
