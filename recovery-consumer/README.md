# Recovery Consumer

Сервис для асинхронной обработки задач восстановления временных рядов.

## Назначение

Recovery worker читает задания восстановления из Kafka topic `recovery-jobs`,
получает данные временного ряда из TimescaleDB, передает их в ML-прослойку
и сохраняет восстановленные значения обратно в БД.

Архитектурный поток:

```text
Recovery Job Manager -> Kafka recovery-jobs -> Recovery Worker -> ML layer -> TimescaleDB