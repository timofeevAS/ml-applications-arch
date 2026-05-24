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


class BlendedDailySeasonalProfileImputer(BaseTimeSeriesModel):
    """
    Улучшенная сезонная модель восстановления пропусков.

    Логика модели:

    1. Строится суточный профиль по каждой секунде суток.
    2. Профиль сглаживается циклическим rolling mean.
    3. При use_weekend_profile=True строятся отдельные профили
       для будней и выходных.
    4. weekday/weekend-профиль мягко смешивается с global-профилем.
    5. На пропуске строится seasonal-прогноз через boundary alignment.
    6. Дополнительно строится linear-прогноз между левой и правой границей.
    7. Итог:
       seasonal_weight * seasonal_prediction
       + (1 - seasonal_weight) * linear_prediction.

    Внутри модели нет if по длине пропуска.
    Модель всегда реализует одну и ту же логику.
    """

    name = "blended_daily_seasonal_profile_imputer"

    def __init__(
        self,
        use_weekend_profile: bool = True,
        boundary_alignment: bool = True,
        profile_smoothing_window_seconds: int = 120,
        seasonal_weight: float = 0.85,
        profile_blend_with_global: float = 0.15,
        clip_to_training_range: bool = True,
        lower_quantile: float = 0.001,
        upper_quantile: float = 0.999,
        random_state: int = 42,
    ) -> None:
        """
        use_weekend_profile:
            Если True, отдельно строятся профили для будних и выходных дней.

        boundary_alignment:
            Если True, сезонный профиль подгоняется к значениям слева и справа
            от пропуска. Сдвиг сезонного профиля к текущему уровню ряда.

        profile_smoothing_window_seconds:
            Размер окна сглаживания суточного профиля в секундах.
            0 или 1 означает без сглаживания.

        seasonal_weight:
            Вес сезонного прогноза в итоговом прогнозе.
            1.0 означает использовать только seasonal-прогноз.
            0.85 означает 85% seasonal + 15% linear.

        profile_blend_with_global:
            Насколько смешивать weekday/weekend-профиль с global-профилем.
            0.0 означает использовать только weekday/weekend-профиль.
            0.15 означает:
                85% weekday/weekend + 15% global.

        clip_to_training_range:
            Если True, итоговые значения ограничиваются диапазоном,
            характерным для обучающей выборки.

        lower_quantile, upper_quantile:
            Квантили для ограничения предсказаний.

        random_state:
            Оставлен для единообразия интерфейса моделей.
        """
        if profile_smoothing_window_seconds < 0:
            raise ValueError(
                "profile_smoothing_window_seconds must be non-negative."
            )

        if not 0.0 <= seasonal_weight <= 1.0:
            raise ValueError("seasonal_weight must be in [0.0, 1.0].")

        if not 0.0 <= profile_blend_with_global <= 1.0:
            raise ValueError("profile_blend_with_global must be in [0.0, 1.0].")

        if not 0.0 <= lower_quantile < upper_quantile <= 1.0:
            raise ValueError(
                "Expected 0.0 <= lower_quantile < upper_quantile <= 1.0."
            )

        self.use_weekend_profile = use_weekend_profile
        self.boundary_alignment = boundary_alignment
        self.profile_smoothing_window_seconds = profile_smoothing_window_seconds
        self.seasonal_weight = seasonal_weight
        self.profile_blend_with_global = profile_blend_with_global
        self.clip_to_training_range = clip_to_training_range
        self.lower_quantile = lower_quantile
        self.upper_quantile = upper_quantile
        self.random_state = random_state

        self.global_profile: np.ndarray | None = None
        self.weekday_profile: np.ndarray | None = None
        self.weekend_profile: np.ndarray | None = None
        self.global_median: float | None = None
        self.training_min_value: float | None = None
        self.training_max_value: float | None = None

        self.is_fitted = False

    def fit(self, data: TimeSeriesInput) -> None:
        """
        Строит суточные профили по обучающей части ряда.
        """
        dataframe = self._build_dataframe(data)
        dataframe = dataframe.dropna(subset=["value"]).reset_index(drop=True)

        if dataframe.empty:
            raise ValueError(
                "Cannot fit BlendedDailySeasonalProfileImputer: "
                "input data is empty."
            )

        self.global_median = float(dataframe["value"].median())

        self.training_min_value = float(
            dataframe["value"].quantile(self.lower_quantile)
        )
        self.training_max_value = float(
            dataframe["value"].quantile(self.upper_quantile)
        )

        dataframe["second_of_day"] = self._second_of_day(dataframe["timestamp"])
        dataframe["is_weekend"] = dataframe["timestamp"].dt.dayofweek >= 5

        self.global_profile = self._build_daily_profile(dataframe)

        if self.use_weekend_profile:
            raw_weekday_profile = self._build_daily_profile(
                dataframe[dataframe["is_weekend"] == False]
            )

            raw_weekend_profile = self._build_daily_profile(
                dataframe[dataframe["is_weekend"] == True]
            )

            self.weekday_profile = self._blend_profile_with_global(
                raw_weekday_profile
            )
            self.weekend_profile = self._blend_profile_with_global(
                raw_weekend_profile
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

        if self.clip_to_training_range:
            result = self._clip_predictions(result)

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

        profile_array = profile.to_numpy(dtype=float)

        profile_array = self._smooth_circular_profile(
            profile=profile_array,
            window=self.profile_smoothing_window_seconds,
        )

        return profile_array.astype(float)

    def _smooth_circular_profile(
        self,
        profile: np.ndarray,
        window: int,
    ) -> np.ndarray:
        """
        Циклически сглаживает суточный профиль.

        Цикличность нужна, чтобы значения около 23:59:59 и 00:00:00
        сглаживались между собой.
        """
        profile = np.asarray(profile, dtype=float)

        if len(profile) == 0:
            return profile

        if window <= 1:
            return profile.copy()

        window = int(window)

        if window > len(profile):
            window = len(profile)

        if window % 2 == 0:
            window += 1

        half_window = window // 2

        padded = np.concatenate(
            [
                profile[-half_window:],
                profile,
                profile[:half_window],
            ]
        )

        smoothed = (
            pd.Series(padded)
            .rolling(window=window, center=True, min_periods=1)
            .mean()
            .to_numpy(dtype=float)
        )

        result = smoothed[half_window:half_window + len(profile)]

        if np.isnan(result).any():
            result = np.where(
                np.isnan(result),
                self._fallback_value(),
                result,
            )

        return result.astype(float)

    def _blend_profile_with_global(
        self,
        profile: np.ndarray,
    ) -> np.ndarray:
        """
        Смешивает weekday/weekend-профиль с global-профилем.
        """
        if self.global_profile is None:
            return profile.astype(float)

        blend = self.profile_blend_with_global

        if blend <= 0.0:
            return profile.astype(float)

        return (
            (1.0 - blend) * profile
            + blend * self.global_profile
        ).astype(float)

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
        start_index: int,
        end_index: int,
    ) -> None:
        """
        Заполняет крайние пропуски ближайшим известным значением.
        """
        if start_index == 0 and end_index < len(values):
            values[start_index:end_index] = values[end_index]
            return

        if start_index > 0 and end_index == len(values):
            values[start_index:end_index] = values[start_index - 1]
            return

        values[start_index:end_index] = self._fallback_value()

    def _predict_gap(
        self,
        values: np.ndarray,
        timestamps: np.ndarray,
        gap: GapInfo,
    ) -> np.ndarray:
        profile_values = self._profile_values_for_gap(
            timestamps=timestamps,
            start_index=gap.start_index,
            end_index=gap.end_index,
        )

        if self.boundary_alignment:
            seasonal_predictions = self._seasonal_predictions_with_alignment(
                values=values,
                timestamps=timestamps,
                gap=gap,
                profile_values=profile_values,
            )
        else:
            seasonal_predictions = profile_values.astype(float)

        linear_predictions = self._linear_predictions_for_gap(
            values=values,
            gap=gap,
        )

        predictions = (
            self.seasonal_weight * seasonal_predictions
            + (1.0 - self.seasonal_weight) * linear_predictions
        )

        return predictions.astype(float)

    def _seasonal_predictions_with_alignment(
        self,
        values: np.ndarray,
        timestamps: np.ndarray,
        gap: GapInfo,
        profile_values: np.ndarray,
    ) -> np.ndarray:
        """
        Строит сезонный прогноз с boundary alignment.

        Линейно меняется только сдвиг между текущим уровнем ряда
        и сезонным профилем.
        """
        gap_length = gap.end_index - gap.start_index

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

    def _linear_predictions_for_gap(
        self,
        values: np.ndarray,
        gap: GapInfo,
    ) -> np.ndarray:
        """
        Строит линейный прогноз между левой и правой границей.

        Используется только как стабилизирующая добавка к сезонному прогнозу.
        """
        gap_length = gap.end_index - gap.start_index

        left_value = float(values[gap.left_index])
        right_value = float(values[gap.right_index])

        return np.linspace(
            start=left_value,
            stop=right_value,
            num=gap_length + 2,
            dtype=float,
        )[1:-1]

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
        """
        if n <= 0:
            return np.array([], dtype=float)

        t = np.arange(1, n + 1, dtype=float)
        t = t / (n + 1)

        return 3 * t**2 - 2 * t**3

    def _clip_predictions(self, values: np.ndarray) -> np.ndarray:
        """
        Ограничивает итоговые значения диапазоном обучающей выборки.
        """
        if self.training_min_value is None or self.training_max_value is None:
            return values

        return np.clip(
            values,
            self.training_min_value,
            self.training_max_value,
        )

    def _fallback_value(self) -> float:
        if self.global_median is not None:
            return float(self.global_median)

        return 0.0