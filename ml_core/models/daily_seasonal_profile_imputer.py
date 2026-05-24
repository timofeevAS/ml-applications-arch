from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ml_core.models.base import BaseTimeSeriesModel
from ml_core.schemas import TimeSeriesInput


@dataclass(slots=True)
class GapInfo:
    """
    Информация об одном непрерывном пропуске во временном ряду.

    start_index:
        Индекс первой пропущенной точки.

    end_index:
        Индекс первой точки после пропуска.
        Сам пропуск занимает диапазон [start_index, end_index).

    left_index:
        Индекс известного значения перед пропуском.

    right_index:
        Индекс известного значения после пропуска.
    """

    start_index: int
    end_index: int
    left_index: int
    right_index: int


class DailySeasonalProfileImputer(BaseTimeSeriesModel):
    """
    Модель восстановления пропусков на основе суточного сезонного профиля.

    Модель предназначена для временных рядов, где значение зависит от времени суток.
    Например, для дорожного трафика обычно есть суточный ритм:
    утро, день, вечер, ночь.

    Принцип работы:

    1. На этапе fit строится типичный суточный профиль:
       для каждой секунды суток считается медианное значение ряда.

    2. На этапе predict для каждой пропущенной точки берется значение
       из суточного профиля по timestamp этой точки.

    3. Чтобы восстановленный участок был согласован с известными значениями
       слева и справа от пропуска, к профилю добавляется плавный сдвиг.

    Важно:
    эта модель НЕ использует линейную интерполяцию как восстановление пропуска.
    Она восстанавливает значения именно по сезонному профилю.
    """

    name = "daily_seasonal_profile_imputer"

    def __init__(
        self,
        use_weekend_profile: bool = True,
        boundary_alignment: bool = True,
        random_state: int = 42,
    ) -> None:
        """
        use_weekend_profile:
            Если True, отдельно строятся профили для будних и выходных дней.

        boundary_alignment:
            Если True, сезонный профиль подгоняется к значениям слева и справа
            от пропуска. Это не линейная интерполяция значений, а сдвиг
            сезонного профиля к текущему уровню ряда.

        random_state:
            Оставлен для единообразия интерфейса моделей.
        """
        self.use_weekend_profile = use_weekend_profile
        self.boundary_alignment = boundary_alignment
        self.random_state = random_state

        self.global_profile: np.ndarray | None = None
        self.weekday_profile: np.ndarray | None = None
        self.weekend_profile: np.ndarray | None = None
        self.global_median: float | None = None

        self.is_fitted = False

    def fit(self, data: TimeSeriesInput) -> None:
        """
        Строит суточный профиль по обучающей части ряда.
        """
        dataframe = self._build_dataframe(data)
        dataframe = dataframe.dropna(subset=["value"]).reset_index(drop=True)

        if dataframe.empty:
            raise ValueError(
                "Cannot fit DailySeasonalProfileImputer: input data is empty."
            )

        self.global_median = float(dataframe["value"].median())

        dataframe["second_of_day"] = self._second_of_day(dataframe["timestamp"])
        dataframe["is_weekend"] = dataframe["timestamp"].dt.dayofweek >= 5

        self.global_profile = self._build_daily_profile(dataframe)

        if self.use_weekend_profile:
            self.weekday_profile = self._build_daily_profile(
                dataframe[dataframe["is_weekend"] == False]
            )

            self.weekend_profile = self._build_daily_profile(
                dataframe[dataframe["is_weekend"] == True]
            )
        else:
            self.weekday_profile = None
            self.weekend_profile = None

        self.is_fitted = True

    def predict(self, data: TimeSeriesInput) -> list[float]:
        """
        Восстанавливает пропуски в переданном временном ряду.
        """
        if not self.is_fitted:
            raise RuntimeError("Model is not fitted.")

        dataframe = self._build_dataframe(data)

        values = dataframe["value"].to_numpy(dtype=float)
        timestamps = dataframe["timestamp"].to_numpy()

        result = values.copy()

        gaps = self._find_gaps(result)

        for gap in gaps:
            gap_predictions = self._predict_gap(
                values=result,
                timestamps=timestamps,
                gap=gap,
            )

            result[gap.start_index:gap.end_index] = gap_predictions

        return result.astype(float).tolist()

    def _build_dataframe(self, data: TimeSeriesInput) -> pd.DataFrame:
        if len(data.timestamps) != len(data.values):
            raise ValueError(
                "timestamps and values must have the same length. "
                f"Got timestamps={len(data.timestamps)}, values={len(data.values)}"
            )

        dataframe = pd.DataFrame(
            {
                "timestamp": pd.to_datetime(
                    data.timestamps,
                    utc=True,
                    errors="coerce",
                ),
                "value": data.values,
            }
        )

        dataframe["value"] = pd.to_numeric(
            dataframe["value"],
            errors="coerce",
        )

        dataframe = dataframe.dropna(subset=["timestamp"])
        dataframe = dataframe.sort_values("timestamp").reset_index(drop=True)

        return dataframe

    def _second_of_day(self, timestamps: pd.Series) -> pd.Series:
        return (
            timestamps.dt.hour * 3600
            + timestamps.dt.minute * 60
            + timestamps.dt.second
        )

    def _build_daily_profile(
        self,
        dataframe: pd.DataFrame,
    ) -> np.ndarray:
        """
        Строит профиль длиной 86400.

        Индекс массива — секунда внутри суток.
        Значение — медианное значение ряда в эту секунду суток.
        """
        if dataframe.empty:
            fill_value = self._fallback_value()
            return np.full(
                shape=86_400,
                fill_value=fill_value,
                dtype=float,
            )

        profile_series = (
            dataframe
            .groupby("second_of_day")["value"]
            .median()
            .sort_index()
        )

        full_index = pd.RangeIndex(start=0, stop=86_400, step=1)

        profile = (
            profile_series
            .reindex(full_index)
            .interpolate(method="linear", limit_direction="both")
            .ffill()
            .bfill()
        )

        if profile.isna().any():
            profile = profile.fillna(self._fallback_value())

        return profile.to_numpy(dtype=float)

    def _find_gaps(self, values: np.ndarray) -> list[GapInfo]:
        is_missing = np.isnan(values)

        gaps: list[GapInfo] = []
        index = 0

        while index < len(values):
            if not is_missing[index]:
                index += 1
                continue

            start_index = index

            while index < len(values) and is_missing[index]:
                index += 1

            end_index = index

            left_index = start_index - 1
            right_index = end_index

            if left_index < 0 or right_index >= len(values):
                self._fill_edge_gap(
                    values=values,
                    timestamps=None,
                    start_index=start_index,
                    end_index=end_index,
                )
                continue

            gaps.append(
                GapInfo(
                    start_index=start_index,
                    end_index=end_index,
                    left_index=left_index,
                    right_index=right_index,
                )
            )

        return gaps

    def _fill_edge_gap(
        self,
        values: np.ndarray,
        timestamps: np.ndarray | None,
        start_index: int,
        end_index: int,
    ) -> None:
        """
        Заполняет крайние пропуски ближайшим известным значением.

        Крайние пропуски не имеют обеих границ, поэтому boundary alignment
        для них невозможен.
        """
        if start_index == 0 and end_index < len(values):
            values[start_index:end_index] = values[end_index]
            return

        if start_index > 0 and end_index == len(values):
            values[start_index:end_index] = values[start_index - 1]
            return

    def _predict_gap(
        self,
        values: np.ndarray,
        timestamps: np.ndarray,
        gap: GapInfo,
    ) -> np.ndarray:
        gap_length = gap.end_index - gap.start_index

        profile_values = self._profile_values_for_gap(
            timestamps=timestamps,
            start_index=gap.start_index,
            end_index=gap.end_index,
        )

        if not self.boundary_alignment:
            return profile_values.astype(float)

        left_value = float(values[gap.left_index])
        right_value = float(values[gap.right_index])

        left_timestamp = pd.Timestamp(timestamps[gap.left_index])
        right_timestamp = pd.Timestamp(timestamps[gap.right_index])

        profile_left = self._profile_value(left_timestamp)
        profile_right = self._profile_value(right_timestamp)

        left_shift = left_value - profile_left
        right_shift = right_value - profile_right

        smooth_weights = self._smooth_weights(gap_length)

        boundary_shifts = (
            left_shift
            + (right_shift - left_shift) * smooth_weights
        )

        predictions = profile_values + boundary_shifts

        return predictions.astype(float)

    def _profile_values_for_gap(
        self,
        timestamps: np.ndarray,
        start_index: int,
        end_index: int,
    ) -> np.ndarray:
        profile_values = []

        for index in range(start_index, end_index):
            timestamp = pd.Timestamp(timestamps[index])
            profile_values.append(self._profile_value(timestamp))

        return np.array(profile_values, dtype=float)

    def _profile_value(self, timestamp: pd.Timestamp) -> float:
        second = (
            timestamp.hour * 3600
            + timestamp.minute * 60
            + timestamp.second
        )

        is_weekend = timestamp.dayofweek >= 5

        if self.use_weekend_profile:
            if is_weekend and self.weekend_profile is not None:
                value = self.weekend_profile[second]
                if np.isfinite(value):
                    return float(value)

            if not is_weekend and self.weekday_profile is not None:
                value = self.weekday_profile[second]
                if np.isfinite(value):
                    return float(value)

        if self.global_profile is not None:
            value = self.global_profile[second]
            if np.isfinite(value):
                return float(value)

        return self._fallback_value()

    def _smooth_weights(self, n: int) -> np.ndarray:
        """
        Возвращает плавные веса от 0 до 1 внутри пропуска.

        Используется smoothstep:
            w(t) = 3t^2 - 2t^3

        Это дает более плавное согласование с границами, чем обычный
        линейный переход.
        """
        t = np.arange(1, n + 1, dtype=float)
        t = t / (n + 1)

        return 3 * t**2 - 2 * t**3

    def _fallback_value(self) -> float:
        if self.global_median is not None:
            return float(self.global_median)

        return 0.0