from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd


@dataclass(slots=True)
class TimeSeriesPreprocessingResult:
    """
    Результат предобработки временного ряда.

    dataframe:
        Регулярный временной ряд после восстановления временной сетки.

    missing_timestamps_count:
        Количество временных меток, которые отсутствовали во входных данных
        и были добавлены препроцессором.

    original_rows_count:
        Количество строк до предобработки.

    processed_rows_count:
        Количество строк после предобработки.

    frequency:
        Частота временного ряда, использованная для восстановления сетки.
    """

    dataframe: pd.DataFrame
    missing_timestamps_count: int
    original_rows_count: int
    processed_rows_count: int
    frequency: str


class TimeSeriesPreprocessor:
    """
    Предобработка временного ряда для ML Core.

    Ожидаемый входной формат:
    - sensor_id;
    - measured_time;
    - value.

    Основная задача:
    - привести measured_time к datetime;
    - привести value к числовому типу;
    - отсортировать измерения по времени;
    - проверить отсутствие дублей по sensor_id + measured_time;
    - восстановить регулярную временную сетку;
    - для добавленных временных меток оставить value = NaN.

    Важно:
    этот класс НЕ восстанавливает value.
    Восстановлением значения занимается модель ML Core.
    """

    def __init__(
        self,
        timestamp_column: str = "measured_time",
        value_column: str = "value",
        sensor_id_column: str = "sensor_id",
        frequency: str = "1min",
        duplicate_strategy: Literal["raise", "drop"] = "raise",
    ) -> None:
        self.timestamp_column = timestamp_column
        self.value_column = value_column
        self.sensor_id_column = sensor_id_column
        self.frequency = frequency
        self.duplicate_strategy = duplicate_strategy

    def transform(self, dataframe: pd.DataFrame) -> TimeSeriesPreprocessingResult:
        """
        Выполняет предобработку временного ряда.

        Возвращает TimeSeriesPreprocessingResult, чтобы можно было использовать
        не только сами данные, но и статистику предобработки.
        """
        original_rows_count = len(dataframe)

        dataframe = dataframe.copy()

        self._validate_required_columns(dataframe)

        dataframe = self._normalize_columns(dataframe)
        dataframe = self._drop_invalid_timestamps(dataframe)
        dataframe = self._process_duplicates(dataframe)
        dataframe = self._sort_values(dataframe)

        restored_dataframe = self._restore_regular_grid(dataframe)

        missing_timestamps_count = int(
            restored_dataframe[self.value_column].isna().sum()
            - dataframe[self.value_column].isna().sum()
        )

        return TimeSeriesPreprocessingResult(
            dataframe=restored_dataframe,
            missing_timestamps_count=missing_timestamps_count,
            original_rows_count=original_rows_count,
            processed_rows_count=len(restored_dataframe),
            frequency=self.frequency,
        )

    def _validate_required_columns(self, dataframe: pd.DataFrame) -> None:
        required_columns = {
            self.timestamp_column,
            self.value_column,
            self.sensor_id_column,
        }

        missing_columns = required_columns - set(dataframe.columns)

        if missing_columns:
            raise ValueError(
                f"Missing required columns: {sorted(missing_columns)}"
            )

    def _normalize_columns(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        dataframe[self.timestamp_column] = pd.to_datetime(
            dataframe[self.timestamp_column],
            utc=True,
            errors="coerce",
        )

        dataframe[self.value_column] = pd.to_numeric(
            dataframe[self.value_column],
            errors="coerce",
        )

        return dataframe

    def _drop_invalid_timestamps(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        return dataframe.dropna(subset=[self.timestamp_column])

    def _process_duplicates(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        duplicate_mask = dataframe.duplicated(
            subset=[self.sensor_id_column, self.timestamp_column],
            keep=False,
        )

        duplicates_count = int(duplicate_mask.sum())

        if duplicates_count == 0:
            return dataframe

        if self.duplicate_strategy == "raise":
            raise ValueError(
                f"Found {duplicates_count} duplicated rows by "
                f"{self.sensor_id_column} + {self.timestamp_column}. "
                "Deduplication is expected to be done before ML Core."
            )

        if self.duplicate_strategy == "drop":
            return dataframe.drop_duplicates(
                subset=[self.sensor_id_column, self.timestamp_column],
                keep="first",
            )

        raise ValueError(f"Unsupported duplicate strategy: {self.duplicate_strategy}")

    def _sort_values(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        return dataframe.sort_values(
            by=[self.sensor_id_column, self.timestamp_column]
        ).reset_index(drop=True)

    def _restore_regular_grid(self, dataframe: pd.DataFrame) -> pd.DataFrame:
        restored_parts: list[pd.DataFrame] = []

        for sensor_id, sensor_dataframe in dataframe.groupby(self.sensor_id_column):
            restored_sensor_dataframe = self._restore_sensor_grid(
                sensor_id=sensor_id,
                sensor_dataframe=sensor_dataframe,
            )

            restored_parts.append(restored_sensor_dataframe)

        if not restored_parts:
            return pd.DataFrame(
                columns=[
                    self.sensor_id_column,
                    self.timestamp_column,
                    self.value_column,
                ]
            )

        restored_dataframe = pd.concat(restored_parts, ignore_index=True)

        return restored_dataframe.sort_values(
            by=[self.sensor_id_column, self.timestamp_column]
        ).reset_index(drop=True)

    def _restore_sensor_grid(
        self,
        sensor_id: int | str,
        sensor_dataframe: pd.DataFrame,
    ) -> pd.DataFrame:
        sensor_dataframe = sensor_dataframe.sort_values(self.timestamp_column)

        start_time = sensor_dataframe[self.timestamp_column].min()
        end_time = sensor_dataframe[self.timestamp_column].max()

        full_time_index = pd.date_range(
            start=start_time,
            end=end_time,
            freq=self.frequency,
            tz="UTC",
        )

        sensor_dataframe = sensor_dataframe.set_index(self.timestamp_column)

        restored = sensor_dataframe[[self.value_column]].reindex(full_time_index)

        restored.index.name = self.timestamp_column
        restored = restored.reset_index()

        restored[self.sensor_id_column] = sensor_id

        return restored[
            [
                self.sensor_id_column,
                self.timestamp_column,
                self.value_column,
            ]
        ]