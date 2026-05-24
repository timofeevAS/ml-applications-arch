from ml_core.models.base import BaseTimeSeriesModel
from ml_core.schemas import TimeSeriesInput


class LinearInterpolationImputer(BaseTimeSeriesModel):
    """
    Модель для восстановления пропущенных значений во временном ряду
    с помощью линейной интерполяции.

    Идея:
    - если значение пропущено между двумя известными точками,
      оно восстанавливается по прямой линии между ними;
    - если пропуск находится в начале ряда, используется первое известное значение;
    - если пропуск находится в конце ряда, используется последнее известное значение.

    Пример:
        [10.0, None, 14.0] -> [10.0, 12.0, 14.0]

    Она не требует обучения, но реализует общий интерфейс ML Core:
    fit() и predict().
    """

    name = "linear_interpolation_imputer"

    def fit(self, data: TimeSeriesInput) -> None:
        """
        Для линейной интерполяции отдельное обучение не требуется.

        Метод оставлен для совместимости с базовым интерфейсом моделей ML Core.
        """
        known_values = [value for value in data.values if value is not None]

        if not known_values:
            raise ValueError("Cannot fit model: no known values in time series.")

    def predict(self, data: TimeSeriesInput) -> list[float]:
        """
        Восстанавливает пропущенные значения во временном ряду.

        Возвращает новый список значений, где None заменены
        интерполированными значениями.
        """
        values = data.values

        if not values:
            return []

        result = list(values)

        known_indices = [
            index
            for index, value in enumerate(values)
            if value is not None
        ]

        if not known_indices:
            raise ValueError("Cannot predict: no known values in time series.")

        # Заполняем пропуски в начале ряда первым известным значением.
        first_known_index = known_indices[0]
        first_known_value = values[first_known_index]

        for index in range(0, first_known_index):
            result[index] = first_known_value

        # Заполняем пропуски между известными точками линейной интерполяцией.
        for left_index, right_index in zip(known_indices, known_indices[1:]):
            left_value = values[left_index]
            right_value = values[right_index]

            gap_size = right_index - left_index

            for index in range(left_index + 1, right_index):
                position = index - left_index
                interpolated_value = left_value + (
                    right_value - left_value
                ) * position / gap_size

                result[index] = interpolated_value

        # Заполняем пропуски в конце ряда последним известным значением.
        last_known_index = known_indices[-1]
        last_known_value = values[last_known_index]

        for index in range(last_known_index + 1, len(values)):
            result[index] = last_known_value

        return [float(value) for value in result]