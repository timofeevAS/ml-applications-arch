from ml_core.models.base import BaseTimeSeriesModel
from ml_core.schemas import TimeSeriesInput


class MeanValueImputer(BaseTimeSeriesModel):
    """
    Простая базовая модель для восстановления пропусков.

    Идея:
    - при обучении считаем среднее по известным значениям;
    - при inference заменяем пропуски на это среднее;
    - остальные значения оставляем без изменений.

    baseline для проверки архитектуры.
    """

    name = "mean_value_imputer"

    def __init__(self) -> None:
        self.mean_value: float | None = None

    def fit(self, data: TimeSeriesInput) -> None:
        known_values = [
            value
            for value in data.values
            if value is not None
        ]

        if not known_values:
            raise ValueError("Cannot fit model: no known values in time series.")

        self.mean_value = sum(known_values) / len(known_values)

    def predict(self, data: TimeSeriesInput) -> list[float]:
        if self.mean_value is None:
            raise RuntimeError("Model is not fitted.")

        return [
            self.mean_value if value is None else value
            for value in data.values
        ]