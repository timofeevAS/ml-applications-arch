from models import RecoveryJobMessage


class MLInferenceClient:
    """
    Локальный клиент ML-прослойки.

    Сейчас ML inference не вынесен в отдельный сервис,
    поэтому worker обращается к ml_core напрямую как к Python-модулю.
    """

    def recover(self, job: RecoveryJobMessage, values: list[dict]) -> list[dict]:
        """
        Заглушка, чтобы проверить поток:
        Kafka -> Recovery Worker -> ML layer -> save result.
        """
        return [
            {
                "timestamp": job.start_time.isoformat(),
                "value": 0.0,
                "is_recovered": True,
                "metadata": {
                    "job_id": job.job_id,
                    "model_name": job.model_name,
                    "model_version": job.model_version,
                },
            }
        ]