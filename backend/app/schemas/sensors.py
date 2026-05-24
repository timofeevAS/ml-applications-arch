from pydantic import BaseModel


class SensorResponse(BaseModel):
    """
    id      номер датчика
    name    название для интерфейса
    source  источник данных
    unit    единица измерения
    """
    id: int
    name: str
    source: str
    unit: str | None = None

