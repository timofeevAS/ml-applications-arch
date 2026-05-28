from typing import Any # noqa: F401

import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from ml_core.models.base import BaseTimeSeriesModel
from ml_core.schemas import TimeSeriesInput


class SklearnTimeFeatureRegressor(BaseTimeSeriesModel):
    """
    Простая обучаемая модель для временных рядов.

    Модель использует календарные признаки временной метки:
    - hour_of_day;
    - day_of_week;
    - month;
    - is_weekend.

    По этим признакам она учится предсказывать значение временного ряда.

    В контексте проекта:
    - X — признаки, извлеченные из timestamp;
    - y — значение временного ряда, например vehicle_count_last_hour.

    Это уже не просто baseline без обучения:
    на этапе fit() обучается RandomForestRegressor,
    а на этапе predict() модель предсказывает значения для пропусков.
    """

    name = "sklearn_time_feature_regressor"

    def __init__(self, random_state: int = 42) -> None:
        self.model = RandomForestRegressor(
            n_estimators=50,
            random_state=random_state,
            n_jobs=-1,
        )
        self.is_fitted = False

    def fit(self, data: TimeSeriesInput) -> None:
        dataframe = self._build_dataframe(data)

        train_dataframe = dataframe[dataframe["value"].notna()]

        if train_dataframe.empty:
            raise ValueError("Cannot fit model: no known values in time series.")

        x_train = train_dataframe[
            ["hour_of_day", "day_of_week", "month", "is_weekend"]
        ]
        y_train = train_dataframe["value"]

        self.model.fit(x_train, y_train)
        self.is_fitted = True

    def predict(self, data: TimeSeriesInput) -> list[float]:
        if not self.is_fitted:
            raise RuntimeError("Model is not fitted.")

        dataframe = self._build_dataframe(data)

        result = dataframe["value"].copy()

        missing_mask = result.isna()

        if missing_mask.any():
            x_missing = dataframe.loc[
                missing_mask,
                ["hour_of_day", "day_of_week", "month", "is_weekend"],
            ]

            result.loc[missing_mask] = self.model.predict(x_missing)

        return result.astype(float).tolist()

    def _build_dataframe(self, data: TimeSeriesInput) -> pd.DataFrame:
        dataframe = pd.DataFrame(
            {
                "timestamp": pd.to_datetime(data.timestamps),
                "value": data.values,
            }
        )

        dataframe["hour_of_day"] = dataframe["timestamp"].dt.hour
        dataframe["day_of_week"] = dataframe["timestamp"].dt.dayofweek
        dataframe["month"] = dataframe["timestamp"].dt.month
        dataframe["is_weekend"] = dataframe["day_of_week"].isin([5, 6]).astype(int)

        return dataframe