from ml_core.models.base import BaseTimeSeriesModel
from ml_core.schemas import TimeSeriesInput


class ModelManagerService:
    """
    Сервис управления моделью.

    Его задача:
    - хранить активную модель;
    - обучать модель;
    - возвращать модель для inference.

    Позже сюда можно добавить:
    - версионирование моделей;
    - загрузку модели из файла;
    - сохранение модели;
    - выбор модели по имени/версии.
    """

    def __init__(self, model: BaseTimeSeriesModel) -> None:
        self.model = model

    def train(self, data: TimeSeriesInput) -> None:
        self.model.fit(data)

    def get_model(self) -> BaseTimeSeriesModel:
        return self.model