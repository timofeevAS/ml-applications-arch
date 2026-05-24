import logging

from core.ml_client import MLInferenceClient
from core.models import RecoveryJobMessage
from core.repo import MeasurementsRepo

logger = logging.getLogger(__name__)


class BatchRecoveryWorker:
    def __init__(self, repo: MeasurementsRepo, ml_client: MLInferenceClient) -> None:
        self.repo = repo
        self.ml_client = ml_client

    def handle(self, job: RecoveryJobMessage) -> None:
        logger.info(
            "Started recovery job job_id=%s sensor_id=%s interval=%s - %s",
            job.job_id,
            job.sensor_id,
            job.start_time.isoformat(),
            job.end_time.isoformat(),
        )

        # 1. Получить фрагмент временного ряда из TimescaleDB
        values = self.repo.get_measurements_for_recovery(
            sensor_external_id=job.sensor_id,
            start_time=job.start_time,
            end_time=job.end_time,
        )

        # 2. Передать данные в ML-прослойку
        restored_points = self.ml_client.recover(job, values)

        # 3. Сохранить восстановленные значения
        self.repo.save_recovered_points(
            sensor_external_id=job.sensor_id,
            points=restored_points,
        )

        logger.info("Finished recovery job job_id=%s", job.job_id)