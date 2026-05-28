import inspect
import json
import pickle
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mlflow
import numpy as np
import pandas as pd
import psycopg2
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from ml_core.models.blended_daily_seasonal_profile_imputer import (
    BlendedDailySeasonalProfileImputer,
)
from ml_core.schemas import TimeSeriesInput
from ml_core.services.inference_service import InferenceService
from ml_core.services.model_manager_service import ModelManagerService


DB_CONFIG = {
    "host": "localhost",
    "port": 15432,
    "dbname": "tsdb",
    "user": "user",
    "password": "password",
}

TABLE_NAME = "measurements_history"
TIME_COLUMN = "measured_at"
TARGET_COLUMN = "value"
ORDER_COLUMN = "id"

# Длинный аварийный нулевой участок.
# Он исключается из сценария "before_after_without_outage".
OUTAGE_START = "2022-06-26 22:33:22+00"
OUTAGE_END = "2022-09-27 14:59:29+00"

# Последние TEST_ROWS строк каждого сценария используются для проверки.
# Остальные строки сценария используются для обучения.
#
# Для быстрого запуска можно поставить 200_000.
# Для финального запуска можно вернуть 1_000_000.
TEST_ROWS = 200_000

# None = брать все доступные строки.
# Для быстрого запуска лучше ограничить, например 3_000_000.
# Для финального запуска можно поставить None или 10_000_000.
RAW_ROWS: int | None = 3_000_000

RANDOM_STATE = 42

MODEL_PARAMS = {
    "use_weekend_profile": True,
    "boundary_alignment": True,
    "profile_smoothing_window_seconds": 120,
    "seasonal_weight": 1.0,
    "profile_blend_with_global": 0.05,
    "clip_to_training_range": True,
    "random_state": RANDOM_STATE,
}

# Если шаг данных 1 секунда:
# 600   = 10 минут
# 1200  = 20 минут
# 1800  = 30 минут
# 3600  = 1 час
# 7200  = 2 часа
# 10800 = 3 часа
#
# Коротких пропусков больше, длинных меньше.
# Все искусственные пропуски будут выбраны так, чтобы они НЕ пересекались.
GAP_CONFIG = {
    600: 6,
    1200: 5,
    1800: 4,
    3600: 3,
    7200: 2,
    10800: 1,
}

GAP_LENGTHS = list(GAP_CONFIG.keys())

# Минимальный зазор между искусственными пропусками.
# 0 означает: достаточно, чтобы пропуски просто не пересекались.
# Можно поставить, например, 60, чтобы между ними была хотя бы 1 минута.
GAP_MIN_DISTANCE_ROWS = 0

MLFLOW_TRACKING_URI = "http://127.0.0.1:5000"
MLFLOW_EXPERIMENT_NAME = "traffic-gap-recovery"
MLFLOW_PARENT_RUN_NAME = "compare-before-after-outage-blended-models"

OUTPUT_DIR = Path("artifacts/outage_model_comparison")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

PLOTS_DIR = OUTPUT_DIR / "plots"
PLOTS_DIR.mkdir(parents=True, exist_ok=True)

MODELS_DIR = OUTPUT_DIR / "models"
MODELS_DIR.mkdir(parents=True, exist_ok=True)

TABLES_DIR = OUTPUT_DIR / "tables"
TABLES_DIR.mkdir(parents=True, exist_ok=True)

METADATA_DIR = OUTPUT_DIR / "metadata"
METADATA_DIR.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    where_sql: str


SCENARIOS = [
    Scenario(
        name="before_outage",
        description=(
            "Train/test only on data before the long zero outage. "
            "Last TEST_ROWS rows of this subset are used as validation."
        ),
        where_sql=f"{TIME_COLUMN} < %(outage_start)s",
    ),
    Scenario(
        name="after_outage",
        description=(
            "Train/test only on data after the long zero outage. "
            "Last TEST_ROWS rows of this subset are used as validation."
        ),
        where_sql=f"{TIME_COLUMN} > %(outage_end)s",
    ),
    Scenario(
        name="before_after_without_outage",
        description=(
            "Train/test on all data before and after the long zero outage. "
            "The outage interval itself is removed. Last TEST_ROWS rows of the "
            "combined valid subset are used as validation."
        ),
        where_sql=(
            f"NOT ({TIME_COLUMN} >= %(outage_start)s "
            f"AND {TIME_COLUMN} <= %(outage_end)s)"
        ),
    ),
]


def run_query(query: str, params: dict | None = None) -> pd.DataFrame:
    with psycopg2.connect(**DB_CONFIG) as connection:
        return pd.read_sql(query, connection, params=params)


def load_scenario_data(scenario: Scenario) -> pd.DataFrame:
    """
    Загружает данные сценария.

    Если RAW_ROWS is None, берутся все строки сценария.

    Если RAW_ROWS задан, берутся последние RAW_ROWS строк сценария,
    а затем они сортируются обратно по времени по возрастанию.
    Это удобно для ускоренного эксперимента: мы проверяем качество
    на недавнем участке, а не на самом начале истории.
    """
    if RAW_ROWS is None:
        limit_sql = ""
        order_sql = f"ORDER BY {TIME_COLUMN}, {ORDER_COLUMN}"
    else:
        limit_sql = f"LIMIT {RAW_ROWS}"
        order_sql = f"ORDER BY {TIME_COLUMN} DESC, {ORDER_COLUMN} DESC"

    query = f"""
        SELECT
            {TIME_COLUMN},
            AVG({TARGET_COLUMN}) AS {TARGET_COLUMN}
        FROM (
            SELECT *
            FROM (
                SELECT
                    {TIME_COLUMN},
                    {TARGET_COLUMN},
                    {ORDER_COLUMN}
                FROM {TABLE_NAME}
                WHERE {TIME_COLUMN} IS NOT NULL
                  AND {TARGET_COLUMN} IS NOT NULL
                  AND {scenario.where_sql}
                {order_sql}
                {limit_sql}
            ) limited_data
            ORDER BY {TIME_COLUMN}, {ORDER_COLUMN}
        ) source_data
        GROUP BY {TIME_COLUMN}
        ORDER BY {TIME_COLUMN};
    """

    dataframe = run_query(
        query,
        params={
            "outage_start": OUTAGE_START,
            "outage_end": OUTAGE_END,
        },
    )

    dataframe[TIME_COLUMN] = pd.to_datetime(
        dataframe[TIME_COLUMN],
        utc=True,
        errors="coerce",
    )
    dataframe[TARGET_COLUMN] = pd.to_numeric(
        dataframe[TARGET_COLUMN],
        errors="coerce",
    )

    dataframe = dataframe.dropna(subset=[TIME_COLUMN, TARGET_COLUMN])
    dataframe = dataframe.sort_values(TIME_COLUMN).reset_index(drop=True)

    return dataframe


def dataframe_to_timeseries_input(dataframe: pd.DataFrame) -> TimeSeriesInput:
    return TimeSeriesInput(
        timestamps=dataframe[TIME_COLUMN].astype(str).tolist(),
        values=dataframe[TARGET_COLUMN].astype(float).tolist(),
    )


def get_time_step_info(dataframe: pd.DataFrame) -> dict:
    deltas = (
        dataframe[TIME_COLUMN]
        .drop_duplicates()
        .sort_values()
        .diff()
        .dropna()
        .dt.total_seconds()
    )

    info = {
        "rows": int(len(dataframe)),
        "min_time": str(dataframe[TIME_COLUMN].min()),
        "max_time": str(dataframe[TIME_COLUMN].max()),
    }

    if not deltas.empty:
        info.update(
            {
                "min_delta_seconds": float(deltas.min()),
                "median_delta_seconds": float(deltas.median()),
                "mean_delta_seconds": float(deltas.mean()),
                "max_delta_seconds": float(deltas.max()),
            }
        )

        top_deltas = deltas.value_counts().head(10)
        info["top_deltas_seconds"] = {
            str(float(index)): int(value)
            for index, value in top_deltas.items()
        }

    return info


def split_train_test(dataframe: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    min_required_rows = TEST_ROWS + max(GAP_LENGTHS) + 2

    if len(dataframe) <= min_required_rows:
        raise ValueError(
            f"Not enough rows: {len(dataframe)}. "
            f"Need more than {min_required_rows}. "
            "Decrease TEST_ROWS or GAP_LENGTHS."
        )

    train_dataframe = dataframe.iloc[:-TEST_ROWS].copy().reset_index(drop=True)
    test_dataframe = dataframe.iloc[-TEST_ROWS:].copy().reset_index(drop=True)

    return train_dataframe, test_dataframe


def train_model(train_data: TimeSeriesInput) -> tuple[InferenceService, object]:
    model = BlendedDailySeasonalProfileImputer(**MODEL_PARAMS)
    model_manager = ModelManagerService(model)
    model_manager.train(train_data)
    trained_model = model_manager.get_model()

    return InferenceService(trained_model), trained_model


def intervals_overlap(
    left_start: int,
    left_end: int,
    right_start: int,
    right_end: int,
    min_distance: int = 0,
) -> bool:
    """
    Проверяет пересечение двух интервалов [start, end).

    min_distance добавляет защитный зазор:
    если min_distance=60, то интервалы должны быть разделены хотя бы 60 строками.
    """
    return not (
        left_end + min_distance <= right_start
        or right_end + min_distance <= left_start
    )


def candidate_overlaps_existing_intervals(
    candidate_start: int,
    candidate_end: int,
    existing_intervals: list[tuple[int, int]],
    min_distance: int = 0,
) -> bool:
    for existing_start, existing_end in existing_intervals:
        if intervals_overlap(
            left_start=candidate_start,
            left_end=candidate_end,
            right_start=existing_start,
            right_end=existing_end,
            min_distance=min_distance,
        ):
            return True

    return False


def choose_non_overlapping_gaps(
    test_rows: int,
    gap_config: dict[int, int],
    random_state: int,
    min_distance: int = 0,
) -> list[tuple[int, int]]:
    """
    Выбирает искусственные пропуски так, чтобы они не пересекались.

    Возвращает список:
        [(gap_start_index, gap_length), ...]

    Логика:
    1. Сначала размещаем самые длинные пропуски.
       Так меньше риск, что для них потом не останется места.
    2. Для каждого пропуска случайно ищем старт.
    3. Если случайный подбор не смог найти место, пробуем fallback через сетку.
    4. В конце сортируем пропуски по стартовому индексу.
    """
    rng = np.random.default_rng(random_state)

    selected_intervals: list[tuple[int, int]] = []
    selected_gaps: list[tuple[int, int]] = []

    sorted_gap_items = sorted(
        gap_config.items(),
        key=lambda item: item[0],
        reverse=True,
    )

    for gap_length, gaps_count in sorted_gap_items:
        if gaps_count <= 0:
            continue

        min_start = 1
        max_start = test_rows - gap_length - 1

        if max_start <= min_start:
            print(
                f"WARNING: cannot create gap_length={gap_length}; "
                f"test_rows={test_rows} is too small."
            )
            continue

        created_for_length = 0
        max_random_attempts = max(10_000, gaps_count * 2_000)

        for _ in range(max_random_attempts):
            if created_for_length >= gaps_count:
                break

            start_index = int(rng.integers(min_start, max_start + 1))
            end_index = start_index + gap_length

            if candidate_overlaps_existing_intervals(
                candidate_start=start_index,
                candidate_end=end_index,
                existing_intervals=selected_intervals,
                min_distance=min_distance,
            ):
                continue

            selected_intervals.append((start_index, end_index))
            selected_gaps.append((start_index, gap_length))
            created_for_length += 1

        if created_for_length < gaps_count:
            # Fallback: если случайно не нашли достаточно мест,
            # идём равномерной сеткой по test-отрезку.
            grid_size = max(1_000, gaps_count * 1_000)
            grid_starts = np.linspace(
                min_start,
                max_start,
                num=grid_size,
                dtype=int,
            )

            for start_index in grid_starts:
                if created_for_length >= gaps_count:
                    break

                start_index = int(start_index)
                end_index = start_index + gap_length

                if candidate_overlaps_existing_intervals(
                    candidate_start=start_index,
                    candidate_end=end_index,
                    existing_intervals=selected_intervals,
                    min_distance=min_distance,
                ):
                    continue

                selected_intervals.append((start_index, end_index))
                selected_gaps.append((start_index, gap_length))
                created_for_length += 1

        if created_for_length < gaps_count:
            print(
                f"WARNING: requested {gaps_count} gaps for length {gap_length}, "
                f"but created only {created_for_length}. "
                "Try increasing TEST_ROWS or decreasing GAP_CONFIG."
            )

    selected_gaps = sorted(selected_gaps, key=lambda item: item[0])

    return selected_gaps


def build_test_gaps(test_rows: int) -> list[tuple[int, int]]:
    gaps = choose_non_overlapping_gaps(
        test_rows=test_rows,
        gap_config=GAP_CONFIG,
        random_state=RANDOM_STATE,
        min_distance=GAP_MIN_DISTANCE_ROWS,
    )

    return gaps


def validate_gaps_do_not_overlap(gaps: list[tuple[int, int]]) -> None:
    """
    Защитная проверка: если где-то ошибка в генерации пропусков,
    сразу падаем до начала долгого evaluate.
    """
    intervals = sorted(
        [(start, start + length) for start, length in gaps],
        key=lambda item: item[0],
    )

    for index in range(1, len(intervals)):
        previous_start, previous_end = intervals[index - 1]
        current_start, current_end = intervals[index]

        if previous_end > current_start:
            raise RuntimeError(
                "Artificial gaps overlap: "
                f"previous=[{previous_start}, {previous_end}), "
                f"current=[{current_start}, {current_end})"
            )


def calculate_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    mask = ~np.isnan(y_pred)
    y_true = y_true[mask]
    y_pred = y_pred[mask]

    if len(y_true) == 0:
        return {
            "mae": np.nan,
            "rmse": np.nan,
            "r2": np.nan,
            "max_abs_error": np.nan,
        }

    errors = y_pred - y_true

    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "r2": float(r2_score(y_true, y_pred)) if len(y_true) > 1 else np.nan,
        "max_abs_error": float(np.max(np.abs(errors))),
    }


def evaluate_on_artificial_gaps(
    inference_service: InferenceService,
    test_dataframe: pd.DataFrame,
) -> pd.DataFrame:
    timestamps = test_dataframe[TIME_COLUMN].astype(str).tolist()
    original_values = test_dataframe[TARGET_COLUMN].astype(float).tolist()
    gaps = build_test_gaps(test_rows=len(test_dataframe))

    validate_gaps_do_not_overlap(gaps)

    print("\nArtificial gaps:")
    for gap_number, (gap_start, gap_length) in enumerate(gaps, start=1):
        gap_end = gap_start + gap_length
        print(
            f"{gap_number:02d}. "
            f"start={gap_start}, "
            f"end={gap_end - 1}, "
            f"length={gap_length}"
        )

    rows = []

    for gap_number, (gap_start, gap_length) in enumerate(gaps, start=1):
        gap_end = gap_start + gap_length
        values_with_gap: list[float | None] = original_values.copy()

        for index in range(gap_start, gap_end):
            values_with_gap[index] = None

        test_data = TimeSeriesInput(
            timestamps=timestamps,
            values=values_with_gap,
        )

        result = inference_service.run(test_data)
        predicted_values = result.predicted_values

        y_true = np.array(original_values[gap_start:gap_end], dtype=float)
        y_pred = np.array(predicted_values[gap_start:gap_end], dtype=float)
        metrics = calculate_metrics(y_true=y_true, y_pred=y_pred)

        rows.append(
            {
                "gap_number": gap_number,
                "gap_length_rows": gap_length,
                "gap_start_index": gap_start,
                "gap_end_index": gap_end - 1,
                "gap_start_time": str(test_dataframe.iloc[gap_start][TIME_COLUMN]),
                "gap_end_time": str(test_dataframe.iloc[gap_end - 1][TIME_COLUMN]),
                **metrics,
            }
        )

    return pd.DataFrame(rows)


def build_summary(results_dataframe: pd.DataFrame) -> pd.DataFrame:
    return (
        results_dataframe
        .groupby("gap_length_rows", as_index=False)
        .agg(
            mae_mean=("mae", "mean"),
            mae_std=("mae", "std"),
            rmse_mean=("rmse", "mean"),
            rmse_std=("rmse", "std"),
            r2_mean=("r2", "mean"),
            max_abs_error_mean=("max_abs_error", "mean"),
        )
        .sort_values("gap_length_rows")
        .reset_index(drop=True)
    )


def log_params_to_mlflow(
    scenario: Scenario,
    train_rows: int,
    test_rows: int,
    time_info: dict,
) -> None:
    mlflow.log_param("model_name", "blended_daily_seasonal_profile_imputer")
    mlflow.log_param("scenario_name", scenario.name)
    mlflow.log_param("scenario_description", scenario.description)
    mlflow.log_param("table_name", TABLE_NAME)
    mlflow.log_param("time_column", TIME_COLUMN)
    mlflow.log_param("target_column", TARGET_COLUMN)
    mlflow.log_param("order_column", ORDER_COLUMN)
    mlflow.log_param("raw_rows", "all" if RAW_ROWS is None else RAW_ROWS)
    mlflow.log_param("train_rows", train_rows)
    mlflow.log_param("test_rows", test_rows)
    mlflow.log_param("test_rows_strategy", "last rows of scenario subset")
    mlflow.log_param("outage_start", OUTAGE_START)
    mlflow.log_param("outage_end", OUTAGE_END)
    mlflow.log_param("gap_lengths", ",".join(map(str, GAP_LENGTHS)))
    mlflow.log_param("gap_min_distance_rows", GAP_MIN_DISTANCE_ROWS)
    mlflow.log_dict(GAP_CONFIG, "metadata/gap_config.json")

    for key, value in MODEL_PARAMS.items():
        mlflow.log_param(key, value)

    for key, value in time_info.items():
        if key == "top_deltas_seconds":
            mlflow.log_dict(value, "metadata/top_deltas_seconds.json")
        else:
            mlflow.log_param(key, value)


def log_metrics_to_mlflow(
    results_dataframe: pd.DataFrame,
    summary_dataframe: pd.DataFrame,
) -> None:
    mlflow.log_metric("mae_mean_overall", float(results_dataframe["mae"].mean()))
    mlflow.log_metric("rmse_mean_overall", float(results_dataframe["rmse"].mean()))
    mlflow.log_metric(
        "max_abs_error_mean_overall",
        float(results_dataframe["max_abs_error"].mean()),
    )

    r2_mean = results_dataframe["r2"].mean()
    if not np.isnan(r2_mean):
        mlflow.log_metric("r2_mean_overall", float(r2_mean))

    for _, row in summary_dataframe.iterrows():
        gap = int(row["gap_length_rows"])
        mlflow.log_metric(f"mae_mean_gap_{gap}", float(row["mae_mean"]))
        mlflow.log_metric(f"rmse_mean_gap_{gap}", float(row["rmse_mean"]))
        mlflow.log_metric(
            f"max_abs_error_mean_gap_{gap}",
            float(row["max_abs_error_mean"]),
        )

        if not np.isnan(row["r2_mean"]):
            mlflow.log_metric(f"r2_mean_gap_{gap}", float(row["r2_mean"]))


def save_model_pickle(model: object, scenario_name: str) -> Path:
    path = MODELS_DIR / f"{scenario_name}_blended_daily_seasonal_profile_imputer.pkl"

    with path.open("wb") as file:
        pickle.dump(model, file)

    return path


def plot_scenario_summary(
    summary_dataframe: pd.DataFrame,
    scenario_name: str,
) -> list[Path]:
    paths = []

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.plot(
        summary_dataframe["gap_length_rows"],
        summary_dataframe["mae_mean"],
        marker="o",
        label="MAE",
    )
    ax.set_title(f"{scenario_name}: MAE by artificial gap length")
    ax.set_xlabel("Gap length, rows")
    ax.set_ylabel("MAE")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()

    path = PLOTS_DIR / f"{scenario_name}_mae_by_gap_length.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.plot(
        summary_dataframe["gap_length_rows"],
        summary_dataframe["rmse_mean"],
        marker="o",
        label="RMSE",
    )
    ax.set_title(f"{scenario_name}: RMSE by artificial gap length")
    ax.set_xlabel("Gap length, rows")
    ax.set_ylabel("RMSE")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()

    path = PLOTS_DIR / f"{scenario_name}_rmse_by_gap_length.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    return paths


def plot_comparison(all_summary: pd.DataFrame) -> list[Path]:
    paths = []

    fig, ax = plt.subplots(figsize=(11, 6))
    for scenario_name, data in all_summary.groupby("scenario"):
        ax.plot(
            data["gap_length_rows"],
            data["mae_mean"],
            marker="o",
            label=scenario_name,
        )

    ax.set_title("MAE comparison by training scenario")
    ax.set_xlabel("Gap length, rows")
    ax.set_ylabel("MAE")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()

    path = PLOTS_DIR / "comparison_mae_by_gap_length.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    fig, ax = plt.subplots(figsize=(11, 6))
    for scenario_name, data in all_summary.groupby("scenario"):
        ax.plot(
            data["gap_length_rows"],
            data["rmse_mean"],
            marker="o",
            label=scenario_name,
        )

    ax.set_title("RMSE comparison by training scenario")
    ax.set_xlabel("Gap length, rows")
    ax.set_ylabel("RMSE")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()

    path = PLOTS_DIR / "comparison_rmse_by_gap_length.png"
    fig.savefig(path, dpi=160)
    plt.close(fig)
    paths.append(path)

    return paths


def save_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def run_scenario(scenario: Scenario) -> dict:
    print("\n" + "=" * 120)
    print(f"SCENARIO: {scenario.name}")
    print("=" * 120)
    print(scenario.description)

    print("\nLoading data...")
    dataframe = load_scenario_data(scenario)
    time_info = get_time_step_info(dataframe)

    print("\nTime info:")
    for key, value in time_info.items():
        print(f"{key}: {value}")

    train_dataframe, test_dataframe = split_train_test(dataframe)

    print("\nDataset split:")
    print("Train rows:", len(train_dataframe))
    print("Test rows:", len(test_dataframe))
    print(
        "Train period:",
        train_dataframe[TIME_COLUMN].min(),
        "->",
        train_dataframe[TIME_COLUMN].max(),
    )
    print(
        "Test period:",
        test_dataframe[TIME_COLUMN].min(),
        "->",
        test_dataframe[TIME_COLUMN].max(),
    )

    train_data = dataframe_to_timeseries_input(train_dataframe)

    with mlflow.start_run(run_name=scenario.name, nested=True):
        log_params_to_mlflow(
            scenario=scenario,
            train_rows=len(train_dataframe),
            test_rows=len(test_dataframe),
            time_info=time_info,
        )

        print("\nTraining model...")
        inference_service, trained_model = train_model(train_data=train_data)

        model_path = save_model_pickle(
            model=trained_model,
            scenario_name=scenario.name,
        )
        mlflow.log_artifact(str(model_path), artifact_path="model")
        print("Saved model:", model_path)

        print("\nEvaluating on artificial gaps...")
        results_dataframe = evaluate_on_artificial_gaps(
            inference_service=inference_service,
            test_dataframe=test_dataframe,
        )
        summary_dataframe = build_summary(results_dataframe)

        results_dataframe.insert(0, "scenario", scenario.name)
        summary_dataframe.insert(0, "scenario", scenario.name)

        detailed_path = TABLES_DIR / f"{scenario.name}_validation_detailed_results.csv"
        summary_path = TABLES_DIR / f"{scenario.name}_validation_summary_results.csv"
        metadata_path = METADATA_DIR / f"{scenario.name}_train_info.json"

        results_dataframe.to_csv(detailed_path, index=False)
        summary_dataframe.to_csv(summary_path, index=False)

        train_info = {
            "scenario": scenario.name,
            "description": scenario.description,
            "model_name": "blended_daily_seasonal_profile_imputer",
            "model_params": MODEL_PARAMS,
            "table_name": TABLE_NAME,
            "time_column": TIME_COLUMN,
            "target_column": TARGET_COLUMN,
            "outage_start": OUTAGE_START,
            "outage_end": OUTAGE_END,
            "raw_rows": "all" if RAW_ROWS is None else RAW_ROWS,
            "train_rows": len(train_dataframe),
            "test_rows": len(test_dataframe),
            "train_min_time": str(train_dataframe[TIME_COLUMN].min()),
            "train_max_time": str(train_dataframe[TIME_COLUMN].max()),
            "test_min_time": str(test_dataframe[TIME_COLUMN].min()),
            "test_max_time": str(test_dataframe[TIME_COLUMN].max()),
            "gap_lengths": GAP_LENGTHS,
            "gap_config": GAP_CONFIG,
            "gap_min_distance_rows": GAP_MIN_DISTANCE_ROWS,
            "time_info": time_info,
        }
        save_json(metadata_path, train_info)

        mlflow.log_artifact(str(detailed_path), artifact_path="tables")
        mlflow.log_artifact(str(summary_path), artifact_path="tables")
        mlflow.log_artifact(str(metadata_path), artifact_path="metadata")

        log_metrics_to_mlflow(
            results_dataframe=results_dataframe,
            summary_dataframe=summary_dataframe,
        )

        for path in plot_scenario_summary(summary_dataframe, scenario.name):
            mlflow.log_artifact(str(path), artifact_path="plots")

        print("\nValidation summary:")
        print(summary_dataframe.to_string(index=False))

        run_id = mlflow.active_run().info.run_id
        print("\nNested MLflow run id:", run_id)

    return {
        "scenario": scenario.name,
        "run_id": run_id,
        "model_path": str(model_path),
        "detailed_results_path": str(detailed_path),
        "summary_results_path": str(summary_path),
        "metadata_path": str(metadata_path),
        "summary": summary_dataframe,
    }


def main() -> None:
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    mlflow.set_experiment(MLFLOW_EXPERIMENT_NAME)

    print("BlendedDailySeasonalProfileImputer source:")
    print(inspect.getfile(BlendedDailySeasonalProfileImputer))

    print("\nExperiment gap configuration:")
    print(json.dumps(GAP_CONFIG, ensure_ascii=False, indent=2))
    print("GAP_MIN_DISTANCE_ROWS:", GAP_MIN_DISTANCE_ROWS)
    print("TEST_ROWS:", TEST_ROWS)
    print("RAW_ROWS:", "all" if RAW_ROWS is None else RAW_ROWS)

    scenario_outputs = []

    with mlflow.start_run(run_name=MLFLOW_PARENT_RUN_NAME):
        mlflow.log_param("comparison_name", MLFLOW_PARENT_RUN_NAME)
        mlflow.log_param("table_name", TABLE_NAME)
        mlflow.log_param("time_column", TIME_COLUMN)
        mlflow.log_param("target_column", TARGET_COLUMN)
        mlflow.log_param("outage_start", OUTAGE_START)
        mlflow.log_param("outage_end", OUTAGE_END)
        mlflow.log_param("test_rows", TEST_ROWS)
        mlflow.log_param("raw_rows", "all" if RAW_ROWS is None else RAW_ROWS)
        mlflow.log_param("gap_lengths", ",".join(map(str, GAP_LENGTHS)))
        mlflow.log_param("gap_min_distance_rows", GAP_MIN_DISTANCE_ROWS)
        mlflow.log_dict(GAP_CONFIG, "metadata/gap_config.json")

        for key, value in MODEL_PARAMS.items():
            mlflow.log_param(key, value)

        for scenario in SCENARIOS:
            scenario_outputs.append(run_scenario(scenario))

        all_summary = pd.concat(
            [output["summary"] for output in scenario_outputs],
            ignore_index=True,
        )

        comparison_summary_path = TABLES_DIR / "comparison_validation_summary.csv"
        all_summary.to_csv(comparison_summary_path, index=False)
        mlflow.log_artifact(str(comparison_summary_path), artifact_path="tables")

        comparison_metadata = {
            "parent_run_name": MLFLOW_PARENT_RUN_NAME,
            "gap_config": GAP_CONFIG,
            "gap_min_distance_rows": GAP_MIN_DISTANCE_ROWS,
            "scenarios": [
                {
                    "scenario": output["scenario"],
                    "run_id": output["run_id"],
                    "model_path": output["model_path"],
                    "summary_results_path": output["summary_results_path"],
                }
                for output in scenario_outputs
            ],
        }
        comparison_metadata_path = METADATA_DIR / "comparison_metadata.json"
        save_json(comparison_metadata_path, comparison_metadata)
        mlflow.log_artifact(str(comparison_metadata_path), artifact_path="metadata")

        for path in plot_comparison(all_summary):
            mlflow.log_artifact(str(path), artifact_path="plots")

        # Логируем агрегированные метрики сравнения в parent run.
        best_by_scenario = (
            all_summary
            .groupby("scenario", as_index=False)
            .agg(
                mae_mean_overall=("mae_mean", "mean"),
                rmse_mean_overall=("rmse_mean", "mean"),
                max_abs_error_mean_overall=("max_abs_error_mean", "mean"),
            )
        )

        for _, row in best_by_scenario.iterrows():
            scenario_name = row["scenario"]
            mlflow.log_metric(
                f"{scenario_name}_mae_mean_overall",
                float(row["mae_mean_overall"]),
            )
            mlflow.log_metric(
                f"{scenario_name}_rmse_mean_overall",
                float(row["rmse_mean_overall"]),
            )
            mlflow.log_metric(
                f"{scenario_name}_max_abs_error_mean_overall",
                float(row["max_abs_error_mean_overall"]),
            )

        print("\n" + "=" * 120)
        print("COMPARISON SUMMARY")
        print("=" * 120)
        print(all_summary.to_string(index=False))

        print("\nParent MLflow run id:", mlflow.active_run().info.run_id)
        print("Done.")


if __name__ == "__main__":
    main()