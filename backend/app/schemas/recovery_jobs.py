from pydantic import BaseModel


class RecoveryJobResponse(BaseModel):
    """
    job_id       номер задачи восстановления
    sensor_id    номер датчика
    status       статус задачи
    input_file   путь к загруженному файлу
    result_file  путь к результату, пока None
    """

    job_id: int
    sensor_id: int
    status: str
    input_file: str | None = None
    result_file: str | None = None
