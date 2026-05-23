import pickle
from pathlib import Path

from ml_core.models.base import BaseTimeSeriesModel


class LocalModelStorage:
    """
    Локальное хранилище моделей.

    Пока модели можно сохранять в файл через pickle.
    В будущем это место можно заменить на MLflow, S3, базу данных
    или другое полноценное model registry.
    """

    def __init__(self, storage_dir: str = "artifacts/models") -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def save(self, model: BaseTimeSeriesModel, version: str) -> Path:
        path = self.storage_dir / f"{model.name}_{version}.pkl"

        with path.open("wb") as file:
            pickle.dump(model, file)

        return path

    def load(self, model_name: str, version: str) -> BaseTimeSeriesModel:
        path = self.storage_dir / f"{model_name}_{version}.pkl"

        if not path.exists():
            raise FileNotFoundError(f"Model file not found: {path}")

        with path.open("rb") as file:
            model = pickle.load(file)

        return model