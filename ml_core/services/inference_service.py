from ml_core.models.base import BaseTimeSeriesModel
from ml_core.schemas import InferenceResult, TimeSeriesInput


class InferenceService:
    """
    Сервис инференса.

    Его задача:
    - принять входной временной ряд X;
    - вызвать модель;
    - вернуть результат Y.
    """

    def __init__(self, model: BaseTimeSeriesModel) -> None:
        self.model = model

    def run(self, data: TimeSeriesInput) -> InferenceResult:
        predicted_values = self.model.predict(data)

        return InferenceResult(
            predicted_values=predicted_values,
            model_name=self.model.name,
            metadata={
                "input_size": len(data.values),
                "missing_values_count": sum(value is None for value in data.values),
            },
        )