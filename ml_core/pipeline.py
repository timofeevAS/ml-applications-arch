from __future__ import annotations

import pickle
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


class RecoveryPipeline:
    """
    Единая точка входа в ML-прослойку для восстановления пропусков.

    Логика:
    - короткие пропуски до 10 минут включительно восстанавливаются линейной интерполяцией;
    - длинные пропуски больше 10 минут восстанавливаются обученной моделью.

    Важно:
    values должен содержать не только сам пропуск, но и контекст:
    - известные точки до пропуска;
    - точки пропуска с value=None;
    - известные точки после пропуска.
    """

    SHORT_GAP_LIMIT = timedelta(minutes=10)

    def find_project_root(start: Path) -> Path:
        start = start.resolve()

        for path in [start, *start.parents]:
            if (path / "pyproject.toml").exists():
                return path

        raise FileNotFoundError("Project root not found")

    PROJECT_ROOT = find_project_root(Path(__file__).parent)

    DEFAULT_MODEL_DIR = (
        PROJECT_ROOT
        / "artifacts"
        / "outage_model_comparison"
        / "models"
    )


    DEFAULT_MODEL_FILES = {
        "latest": "before_after_without_outage_blended_daily_seasonal_profile_imputer.pkl",
        "before_after_without_outage": "before_after_without_outage_blended_daily_seasonal_profile_imputer.pkl",
        "before_outage": "before_outage_blended_daily_seasonal_profile_imputer.pkl",
        "after_outage": "after_outage_blended_daily_seasonal_profile_imputer.pkl",
    }

    def __init__(
        self,
        model_dir: str | Path | None = None,
        short_gap_limit: timedelta | None = None,
    ) -> None:
        self.model_dir = Path(model_dir) if model_dir is not None else self.DEFAULT_MODEL_DIR
        self.short_gap_limit = short_gap_limit or self.SHORT_GAP_LIMIT
        self._loaded_models: dict[str, Any] = {}

    def recover(
        self,
        sensor_id: str,
        start_time: datetime,
        end_time: datetime,
        values: list[dict[str, Any]],
        model_name: str,
        model_version: str = "latest",
        metadata: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        normalized_start_time = self._parse_datetime(start_time)
        normalized_end_time = self._parse_datetime(end_time)

        if normalized_end_time < normalized_start_time:
            raise ValueError(
                "end_time must be greater than or equal to start_time. "
                f"Got start_time={start_time}, end_time={end_time}."
            )

        if not values:
            raise ValueError(
                "values must not be empty. "
                "RecoveryPipeline expects a time window with gap and context points."
            )

        points = self._normalize_points(values)

        strategy = self._choose_strategy(
            start_time=normalized_start_time,
            end_time=normalized_end_time,
        )

        if strategy == "linear_interpolation":
            restored_values = self._predict_with_linear_interpolation(points)

        elif strategy == "trained_model":
            restored_values = self._predict_with_trained_model(
                points=points,
                sensor_id=sensor_id,
                model_name=model_name,
                model_version=model_version,
                metadata=metadata,
            )

        else:
            raise RuntimeError(f"Unsupported recovery strategy: {strategy}")

        return self._build_recovered_points(
            points=points,
            restored_values=restored_values,
            sensor_id=sensor_id,
            start_time=normalized_start_time,
            end_time=normalized_end_time,
            strategy=strategy,
            model_name=(
                "linear_interpolation"
                if strategy == "linear_interpolation"
                else model_name
            ),
            model_version=(
                "none"
                if strategy == "linear_interpolation"
                else model_version
            ),
            metadata=metadata,
        )

    def _choose_strategy(
        self,
        start_time: datetime,
        end_time: datetime,
    ) -> str:
        gap_duration = end_time - start_time

        if gap_duration <= self.short_gap_limit:
            return "linear_interpolation"

        return "trained_model"

    def _normalize_points(
        self,
        values: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        normalized_points: list[dict[str, Any]] = []

        for point in values:
            timestamp = point.get("timestamp", point.get("measured_at"))

            if timestamp is None:
                raise ValueError(
                    "Each point must contain 'timestamp' or 'measured_at'. "
                    f"Got point={point}."
                )

            normalized_points.append(
                {
                    **point,
                    "timestamp": self._parse_datetime(timestamp),
                    "value": point.get("value"),
                    "metadata": (
                        point.get("metadata")
                        or point.get("value_metadata")
                        or {}
                    ),
                }
            )

        normalized_points.sort(key=lambda item: item["timestamp"])
        return normalized_points

    def _parse_datetime(self, value: Any) -> datetime:
        if isinstance(value, datetime):
            return value

        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))

        raise ValueError(f"Unsupported timestamp type: {type(value)!r}")

    def _predict_with_linear_interpolation(
        self,
        points: list[dict[str, Any]],
    ) -> list[float]:
        """
        Простая линейная интерполяция по timestamp.

        Для каждой точки:
        - если value уже известен, возвращаем его;
        - если value=None, ищем ближайшую известную точку слева и справа;
        - если есть обе стороны, интерполируем;
        - если есть только одна сторона, берем ближайшее известное значение.
        """
        restored_values: list[float] = []

        for index, point in enumerate(points):
            value = point.get("value")

            if value is not None:
                restored_values.append(float(value))
                continue

            previous_point = self._find_previous_known_point(points, index)
            next_point = self._find_next_known_point(points, index)

            if previous_point is not None and next_point is not None:
                restored_value = self._interpolate_value(
                    target_time=point["timestamp"],
                    previous_time=previous_point["timestamp"],
                    previous_value=float(previous_point["value"]),
                    next_time=next_point["timestamp"],
                    next_value=float(next_point["value"]),
                )

            elif previous_point is not None:
                restored_value = float(previous_point["value"])

            elif next_point is not None:
                restored_value = float(next_point["value"])

            else:
                raise ValueError(
                    "Cannot interpolate values because there are no known "
                    "points before or after the gap."
                )

            restored_values.append(float(restored_value))

        return restored_values

    def _find_previous_known_point(
        self,
        points: list[dict[str, Any]],
        index: int,
    ) -> dict[str, Any] | None:
        for previous_index in range(index - 1, -1, -1):
            if points[previous_index].get("value") is not None:
                return points[previous_index]

        return None

    def _find_next_known_point(
        self,
        points: list[dict[str, Any]],
        index: int,
    ) -> dict[str, Any] | None:
        for next_index in range(index + 1, len(points)):
            if points[next_index].get("value") is not None:
                return points[next_index]

        return None

    def _interpolate_value(
        self,
        target_time: datetime,
        previous_time: datetime,
        previous_value: float,
        next_time: datetime,
        next_value: float,
    ) -> float:
        total_seconds = (next_time - previous_time).total_seconds()

        if total_seconds == 0:
            return previous_value

        target_seconds = (target_time - previous_time).total_seconds()
        ratio = target_seconds / total_seconds

        return previous_value + ratio * (next_value - previous_value)

    def _predict_with_trained_model(
        self,
        points: list[dict[str, Any]],
        sensor_id: str,
        model_name: str,
        model_version: str,
        metadata: dict[str, Any] | None,
    ) -> list[float]:
        model = self._load_trained_model(
            model_name=model_name,
            model_version=model_version,
        )

        try:
            from ml_core.schemas import TimeSeriesInput
        except ImportError as error:
            raise ImportError(
                "Cannot import TimeSeriesInput from ml_core.schemas. "
                "Check that ml_core/schemas.py exists."
            ) from error

        input_data = TimeSeriesInput(
            timestamps=[point["timestamp"] for point in points],
            values=[point.get("value") for point in points],
            metadata={
                "sensor_id": sensor_id,
                **(metadata or {}),
            },
        )

        restored_values = model.predict(input_data)

        if len(restored_values) != len(points):
            raise ValueError(
                "Model returned invalid number of values. "
                f"Expected {len(points)}, got {len(restored_values)}."
            )

        return [float(value) for value in restored_values]

    def _load_trained_model(
        self,
        model_name: str,
        model_version: str,
    ) -> Any:
        cache_key = f"{model_name}:{model_version}"

        if cache_key in self._loaded_models:
            return self._loaded_models[cache_key]

        model_path = self._resolve_model_path(
            model_name=model_name,
            model_version=model_version,
        )

        with model_path.open("rb") as file:
            model = pickle.load(file)

        self._loaded_models[cache_key] = model
        return model

    def _resolve_model_path(
        self,
        model_name: str,
        model_version: str,
    ) -> Path:
        if model_version in self.DEFAULT_MODEL_FILES:
            model_file_name = self.DEFAULT_MODEL_FILES[model_version]
        else:
            model_file_name = f"{model_version}_{model_name}.pkl"

        model_path = self.model_dir / model_file_name

        if not model_path.exists():
            raise FileNotFoundError(
                "Trained model artifact was not found. "
                f"Expected path: {model_path}. "
                "Check model_dir, model_name and model_version."
            )

        return model_path

    def _build_recovered_points(
        self,
        points: list[dict[str, Any]],
        restored_values: list[float],
        sensor_id: str,
        start_time: datetime,
        end_time: datetime,
        strategy: str,
        model_name: str,
        model_version: str,
        metadata: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        if len(points) != len(restored_values):
            raise ValueError(
                "Model returned invalid number of values. "
                f"Expected {len(points)}, got {len(restored_values)}."
            )

        result: list[dict[str, Any]] = []

        for point, restored_value in zip(points, restored_values, strict=True):
            timestamp = point["timestamp"]

            if not self._is_inside_gap(
                timestamp=timestamp,
                start_time=start_time,
                end_time=end_time,
            ):
                continue

            original_value = point.get("value")

            if original_value is not None:
                continue

            result.append(
                {
                    **point,
                    "timestamp": timestamp.isoformat(),
                    "value": float(restored_value),
                    "is_recovered": True,
                    "metadata": {
                        **point.get("metadata", {}),
                        "sensor_id": sensor_id,
                        "model_name": model_name,
                        "model_version": model_version,
                        "pipeline_mode": "gap_aware",
                        "recovery_strategy": strategy,
                        "gap_start": start_time.isoformat(),
                        "gap_end": end_time.isoformat(),
                        **(metadata or {}),
                    },
                }
            )

        return result

    def _is_inside_gap(
        self,
        timestamp: datetime,
        start_time: datetime,
        end_time: datetime,
    ) -> bool:
        return start_time <= timestamp <= end_time