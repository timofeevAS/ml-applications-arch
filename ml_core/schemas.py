from dataclasses import dataclass
from typing import Any # noqa: F401


@dataclass
class TimeSeriesInput:
    """
    Входные данные для ML Core.

    timestamps — список временных меток.
    values — список значений временного ряда.
    metadata — дополнительные параметры, если понадобятся.
    """

    timestamps: list[Any]
    values: list[float | None]
    metadata: dict[str, Any] | None = None


@dataclass
class InferenceResult:
    """
    Результат работы ML Core.

    predicted_values — восстановленные/предсказанные значения.
    model_name — название использованной модели.
    metadata — техническая информация о результате.
    """

    predicted_values: list[float]
    model_name: str
    metadata: dict[str, Any] | None = None