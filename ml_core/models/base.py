from abc import ABC, abstractmethod

from ml_core.schemas import TimeSeriesInput


class BaseTimeSeriesModel(ABC):
    """
    Базовый интерфейс для всех моделей ML Core.

    Любая модель должна уметь:
    1. обучаться через fit;
    2. делать прогноз/восстановление через predict.
    """

    name: str

    @abstractmethod
    def fit(self, data: TimeSeriesInput) -> None:
        pass

    @abstractmethod
    def predict(self, data: TimeSeriesInput) -> list[float]:
        pass