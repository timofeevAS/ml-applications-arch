import { lazy, Suspense, useEffect, useState } from "react";
import type { UIEvent } from "react";
import "./App.css";

const ReadingsPlot = lazy(() =>
  import("./ReadingsPlot").then((module) => ({
    default: module.ReadingsPlot,
  }))
);

const READINGS_PAGE_SIZE = 100;
const DEFAULT_RANGE_HOURS = 6;

type Sensor = {
  id: number;
  name: string;
  source: string;
  unit: string | null;
};

type Reading = {
  timestamp: string;
  value: number | null;
  is_recovered: boolean;
  metadata: Record<string, unknown>;
};

type Summary = {
  sensor_id: number;
  points_count: number;
  missing_count: number;
  recovered_count: number;
  not_recovered_count: number;
};

type RecoveryJobResponse = {
  job_id: number;
  sensor_id: number;
  status: string;
  input_file: string;
  result_file: string | null;
};

type ReadingStatus = "original" | "missing" | "recovered";
type ActiveTab = "monitoring" | "batch";

function getReadingStatus(reading: Reading): ReadingStatus {
  if (reading.value === null) {
    return "missing";
  }

  if (reading.is_recovered) {
    return "recovered";
  }

  return "original";
}

function getStatusLabel(status: ReadingStatus): string {
  if (status === "missing") {
    return "пропуск";
  }

  if (status === "recovered") {
    return "восстановлено";
  }

  return "исходное";
}

function getJobStatusLabel(status: string): string {
  if (status === "created") {
    return "создана";
  }

  if (status === "progress") {
    return "выполняется";
  }

  if (status === "done") {
    return "завершена";
  }

  if (status === "error") {
    return "ошибка";
  }

  return status;
}

function toDatetimeLocalValue(date: Date): string {
  const timezoneOffsetMs = date.getTimezoneOffset() * 60 * 1000;

  return new Date(date.getTime() - timezoneOffsetMs)
    .toISOString()
    .slice(0, 16);
}

function getDefaultDateRange() {
  const to = new Date();
  const from = new Date(to.getTime() - DEFAULT_RANGE_HOURS * 60 * 60 * 1000);

  return {
    from: toDatetimeLocalValue(from),
    to: toDatetimeLocalValue(to),
  };
}

function toApiDate(value: string): string {
  return new Date(value).toISOString();
}

function App() {
  const [defaultDateRange] = useState(getDefaultDateRange);
  const [sensors, setSensors] = useState<Sensor[]>([]);
  const [selectedSensorId, setSelectedSensorId] = useState<number | null>(null);

  const [readings, setReadings] = useState<Reading[]>([]);
  const [visibleReadingsCount, setVisibleReadingsCount] =
    useState(READINGS_PAGE_SIZE);
  const [summary, setSummary] = useState<Summary | null>(null);

  const [isLoadingSensors, setIsLoadingSensors] = useState(true);
  const [isLoadingData, setIsLoadingData] = useState(false);

  const [error, setError] = useState("");
  const [dataError, setDataError] = useState("");

  const [activeTab, setActiveTab] = useState<ActiveTab>("monitoring");

  const [from, setFrom] = useState(defaultDateRange.from);
  const [to, setTo] = useState(defaultDateRange.to);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isCreatingJob, setIsCreatingJob] = useState(false);
  const [recoveryJob, setRecoveryJob] = useState<RecoveryJobResponse | null>(
    null
  );
  const [recoveryJobError, setRecoveryJobError] = useState("");

  const [recoveryJobs, setRecoveryJobs] = useState<RecoveryJobResponse[]>([]);
  const [isLoadingJobs, setIsLoadingJobs] = useState(false);
  const [jobsError, setJobsError] = useState("");
  const [jobsStatusFilter, setJobsStatusFilter] = useState("");

  useEffect(() => {
    fetch("/api/sensors")
      .then((response) => {
        if (!response.ok) {
          throw new Error("Failed to load sensors");
        }

        return response.json();
      })
      .then((data: Sensor[]) => {
        setSensors(data);

        if (data.length > 0) {
          setSelectedSensorId(data[0].id);
        }
      })
      .catch(() => {
        setError("Не удалось загрузить датчики");
      })
      .finally(() => {
        setIsLoadingSensors(false);
      });
  }, []);

  async function loadSensorData(sensorId: number) {
    setIsLoadingData(true);
    setDataError("");

    const params = new URLSearchParams();

    if (from) {
      params.set("from", toApiDate(from));
    }

    if (to) {
      params.set("to", toApiDate(to));
    }

    const query = params.toString();
    const readingsUrl = query
      ? `/api/sensors/${sensorId}/readings?${query}`
      : `/api/sensors/${sensorId}/readings`;

    try {
      const readingsResponse = await fetch(readingsUrl);

      if (!readingsResponse.ok) {
        throw new Error("Failed to load readings");
      }

      const readingsData: Reading[] = await readingsResponse.json();
      setReadings(readingsData);

      const summaryResponse = await fetch(`/api/sensors/${sensorId}/summary`);

      if (summaryResponse.ok) {
        const summaryData: Summary = await summaryResponse.json();
        setSummary(summaryData);
      } else {
        setSummary(null);
      }
    } catch {
      setDataError("Не удалось загрузить измерения датчика");
      setReadings([]);
      setSummary(null);
    } finally {
      setIsLoadingData(false);
    }
  }

  async function loadRecoveryJobs() {
    setIsLoadingJobs(true);
    setJobsError("");

    const params = new URLSearchParams();

    if (jobsStatusFilter) {
      params.set("status", jobsStatusFilter);
    }

    const query = params.toString();
    const url = query ? `/api/recovery-jobs?${query}` : "/api/recovery-jobs";

    try {
      const response = await fetch(url);

      if (!response.ok) {
        throw new Error("Failed to load recovery jobs");
      }

      const data: RecoveryJobResponse[] = await response.json();
      setRecoveryJobs(data);
    } catch {
      setJobsError("Не удалось загрузить историю задач");
    } finally {
      setIsLoadingJobs(false);
    }
  }

  async function createRecoveryJob() {
    if (selectedSensorId === null) {
      setRecoveryJobError("Сначала выберите датчик");
      return;
    }

    if (selectedFile === null) {
      setRecoveryJobError("Сначала выберите CSV-файл");
      return;
    }

    setIsCreatingJob(true);
    setRecoveryJobError("");
    setRecoveryJob(null);

    const formData = new FormData();
    formData.append("sensor_id", String(selectedSensorId));
    formData.append("file", selectedFile);

    try {
      const response = await fetch("/api/recovery-jobs", {
        method: "POST",
        body: formData,
      });

      const responseText = await response.text();

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}: ${responseText}`);
      }

      const data: RecoveryJobResponse = JSON.parse(responseText);
      setRecoveryJob(data);

      await loadRecoveryJobs();
    } catch (error) {
      if (error instanceof Error) {
        setRecoveryJobError(error.message);
      } else {
        setRecoveryJobError("Не удалось создать задачу восстановления");
      }
    } finally {
      setIsCreatingJob(false);
    }
  }

  async function refreshRecoveryJobStatus(jobId: number) {
    setRecoveryJobError("");

    try {
      const response = await fetch(`/api/recovery-jobs/${jobId}`);

      if (!response.ok) {
        throw new Error("Failed to load recovery job status");
      }

      const data: RecoveryJobResponse = await response.json();
      setRecoveryJob(data);

      setRecoveryJobs((jobs) => {
        const exists = jobs.some((job) => job.job_id === data.job_id);

        if (!exists) {
          return [data, ...jobs];
        }

        return jobs.map((job) => (job.job_id === data.job_id ? data : job));
      });
    } catch {
      setRecoveryJobError("Не удалось обновить статус задачи");
    }
  }

  async function downloadRecoveryResult(jobId: number) {
    setRecoveryJobError("");

    try {
      const response = await fetch(`/api/recovery-jobs/${jobId}/result`);

      if (!response.ok) {
        throw new Error("Failed to download result");
      }

      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);

      const link = document.createElement("a");
      link.href = url;
      link.download = `recovery_job_${jobId}_result.csv`;

      document.body.appendChild(link);
      link.click();
      link.remove();

      window.URL.revokeObjectURL(url);
    } catch {
      setRecoveryJobError("Не удалось скачать результат");
    }
  }

  useEffect(() => {
    if (selectedSensorId === null) {
      return;
    }

    const timeoutId = window.setTimeout(() => {
      loadSensorData(selectedSensorId);
    }, 400);

    return () => {
      window.clearTimeout(timeoutId);
    };
  }, [selectedSensorId, from, to]);

  useEffect(() => {
    if (recoveryJob === null) {
      return;
    }

    if (recoveryJob.status === "done" || recoveryJob.status === "error") {
      return;
    }

    const intervalId = window.setInterval(() => {
      refreshRecoveryJobStatus(recoveryJob.job_id);
    }, 3000);

    return () => {
      window.clearInterval(intervalId);
    };
  }, [recoveryJob]);

  useEffect(() => {
    if (activeTab === "batch") {
      loadRecoveryJobs();
    }
  }, [activeTab, jobsStatusFilter]);

  useEffect(() => {
    setVisibleReadingsCount(READINGS_PAGE_SIZE);
  }, [readings]);

  const selectedSensor = sensors.find(
    (sensor) => sensor.id === selectedSensorId
  );

  const pointsCount = summary?.points_count ?? readings.length;
  const missingCount =
    summary?.missing_count ??
    readings.filter((reading) => reading.value === null).length;
  const recoveredCount =
    summary?.recovered_count ??
    readings.filter((reading) => reading.is_recovered).length;
  const notRecoveredCount =
    summary?.not_recovered_count ??
    readings.filter((reading) => reading.value === null).length;
  const visibleReadings = readings.slice(0, visibleReadingsCount);
  const hasMoreReadings = visibleReadingsCount < readings.length;

  function loadMoreReadings() {
    setVisibleReadingsCount((currentCount) =>
      Math.min(currentCount + READINGS_PAGE_SIZE, readings.length)
    );
  }

  function handleReadingsTableScroll(event: UIEvent<HTMLDivElement>) {
    if (!hasMoreReadings) {
      return;
    }

    const element = event.currentTarget;
    const remainingScroll =
      element.scrollHeight - element.scrollTop - element.clientHeight;

    if (remainingScroll < 120) {
      loadMoreReadings();
    }
  }

  return (
    <main className="page">
      <header className="page-header">
        <h1>Панель мониторинга датчиков</h1>
      </header>

      <nav className="tabs">
        <button
          className={activeTab === "monitoring" ? "tab active" : "tab"}
          type="button"
          onClick={() => setActiveTab("monitoring")}
        >
          Мониторинг
        </button>

        <button
          className={activeTab === "batch" ? "tab active" : "tab"}
          type="button"
          onClick={() => setActiveTab("batch")}
        >
          Пакетное восстановление
        </button>
      </nav>

      {activeTab === "monitoring" && (
        <>
          <section className="monitoring-layout">
            <aside className="sensor-sidebar">
              <h2>Датчики</h2>

              <label className="field">
                Выберите датчик
                <select
                  value={selectedSensorId ?? ""}
                  onChange={(event) =>
                    setSelectedSensorId(Number(event.target.value))
                  }
                  disabled={isLoadingSensors || sensors.length === 0}
                >
                  {sensors.map((sensor) => (
                    <option key={sensor.id} value={sensor.id}>
                      {sensor.name}
                    </option>
                  ))}
                </select>
              </label>

              {selectedSensor && (
                <div className="sensor-info">
                  <div>
                    <span>Источник:</span> {selectedSensor.source}
                  </div>
                  <div>
                    <span>Единица:</span>{" "}
                    {selectedSensor.unit ?? "не указана"}
                  </div>
                </div>
              )}

              <div className="filters-block">
                <label className="field">
                  С
                  <input
                    type="datetime-local"
                    value={from}
                    onChange={(event) => setFrom(event.target.value)}
                  />
                </label>

                <label className="field">
                  По
                  <input
                    type="datetime-local"
                    value={to}
                    onChange={(event) => setTo(event.target.value)}
                  />
                </label>
              </div>

              {isLoadingSensors && (
                <p className="muted">Загрузка датчиков...</p>
              )}

              {isLoadingData && <p className="muted">Загрузка измерений...</p>}

              {error && <p className="error">{error}</p>}

              {dataError && <p className="error">{dataError}</p>}
            </aside>

            <section className="chart-card">
              <h2>График значений</h2>

              <div className="legend">
                <span className="legend-item line">значения</span>
                <span className="legend-item recovered">восстановлено</span>
                <span className="legend-item missing">пропуск</span>
              </div>

              {readings.length === 0 ? (
                <p className="muted">
                  Нет данных для выбранного датчика и периода.
                </p>
              ) : (
                <div className="line-chart-wrapper">
                  <Suspense
                    fallback={
                      <div className="line-chart-loading">
                        Загрузка графика...
                      </div>
                    }
                  >
                    <ReadingsPlot readings={readings} />
                  </Suspense>
                </div>
              )}
            </section>
          </section>

          <section className="cards">
            <div className="card">
              <span>Всего точек</span>
              <strong>{pointsCount}</strong>
            </div>

            <div className="card">
              <span>Пропусков</span>
              <strong>{missingCount}</strong>
            </div>

            <div className="card">
              <span>Восстановлено</span>
              <strong>{recoveredCount}</strong>
            </div>

            <div className="card">
              <span>Ожидает восстановления</span>
              <strong>{notRecoveredCount}</strong>
            </div>
          </section>

          <section className="panel">
            <h2>Последние измерения</h2>

            <div
              className="readings-table-wrapper"
              onScroll={handleReadingsTableScroll}
            >
              <table>
                <thead>
                  <tr>
                    <th>Время</th>
                    <th>Значение</th>
                    <th>Статус</th>
                  </tr>
                </thead>

                <tbody>
                  {visibleReadings.map((reading) => {
                    const status = getReadingStatus(reading);

                    return (
                      <tr key={reading.timestamp}>
                        <td>{reading.timestamp}</td>
                        <td>{reading.value === null ? "—" : reading.value}</td>
                        <td>
                          <span className={`status ${status}`}>
                            {getStatusLabel(status)}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="readings-table-footer">
              Показано {visibleReadings.length} из {readings.length}
            </div>
          </section>
        </>
      )}

      {activeTab === "batch" && (
        <section className="panel">
          <h2>Пакетное восстановление</h2>

          <p className="muted">
            Загрузите CSV-файл с историческими данными
          </p>

          <div className="batch-form">
            <label className="field">
              Датчик
              <select
                value={selectedSensorId ?? ""}
                onChange={(event) =>
                  setSelectedSensorId(Number(event.target.value))
                }
                disabled={isLoadingSensors || sensors.length === 0}
              >
                {sensors.map((sensor) => (
                  <option key={sensor.id} value={sensor.id}>
                    {sensor.name}
                  </option>
                ))}
              </select>
            </label>

            <label className="field">
              CSV-файл
              <input
                type="file"
                accept=".csv"
                onChange={(event) => {
                  const file = event.target.files?.[0] ?? null;
                  setSelectedFile(file);
                  setRecoveryJob(null);
                  setRecoveryJobError("");
                }}
              />
            </label>

            <button
              className="refresh-button"
              type="button"
              disabled={
                selectedSensorId === null ||
                selectedFile === null ||
                isCreatingJob
              }
              onClick={createRecoveryJob}
            >
              {isCreatingJob ? "Создание..." : "Создать задачу"}
            </button>
          </div>

          {selectedFile && (
            <p className="muted">Выбран файл: {selectedFile.name}</p>
          )}

          {recoveryJobError && <p className="error">{recoveryJobError}</p>}

          {recoveryJob && (
            <div className="job-result">
              <h3>Текущая задача восстановления</h3>

              <div className="job-details">
                <div className="job-detail-row">
                  <span>ID задачи</span>
                  <strong>{recoveryJob.job_id}</strong>
                </div>

                <div className="job-detail-row">
                  <span>ID датчика</span>
                  <strong>{recoveryJob.sensor_id}</strong>
                </div>

                <div className="job-detail-row">
                  <span>Статус</span>
                  <strong>{getJobStatusLabel(recoveryJob.status)}</strong>
                </div>

                <div className="job-detail-row">
                  <span>Результат</span>
                  <strong className="job-detail-path">
                    {recoveryJob.result_file ?? "пока не готов"}
                  </strong>
                </div>
              </div>

              {recoveryJob.status === "done" &&
                recoveryJob.result_file !== null && (
                  <div className="job-actions">
                    <button
                      className="download-button"
                      type="button"
                      onClick={() =>
                        downloadRecoveryResult(recoveryJob.job_id)
                      }
                    >
                      Скачать результат
                    </button>
                  </div>
                )}
            </div>
          )}

          <div className="jobs-history">
            <h3>История задач восстановления</h3>

            <div className="jobs-toolbar">
              <label className="field">
                Фильтр по статусу
                <select
                  value={jobsStatusFilter}
                  onChange={(event) => setJobsStatusFilter(event.target.value)}
                >
                  <option value="">Все статусы</option>
                  <option value="created">Создана</option>
                  <option value="progress">Выполняется</option>
                  <option value="done">Завершена</option>
                  <option value="error">Ошибка</option>
                </select>
              </label>

              <button
                className="refresh-button"
                type="button"
                onClick={loadRecoveryJobs}
                disabled={isLoadingJobs}
              >
                {isLoadingJobs ? "Загрузка..." : "Обновить список"}
              </button>
            </div>

            {jobsError && <p className="error">{jobsError}</p>}

            {recoveryJobs.length === 0 ? (
              <p className="muted">Задач восстановления пока нет.</p>
            ) : (
              <div className="jobs-table-wrapper">
                <table>
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Датчик</th>
                      <th>Статус</th>
                      <th>Input file</th>
                      <th>Result file</th>
                    </tr>
                  </thead>

                  <tbody>
                    {recoveryJobs.map((job) => (
                      <tr key={job.job_id}>
                        <td>{job.job_id}</td>
                        <td>{job.sensor_id}</td>
                        <td>
                          <span className={`job-status ${job.status}`}>
                            {getJobStatusLabel(job.status)}
                          </span>
                        </td>
                        <td>{job.input_file}</td>
                        <td>{job.result_file ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      )}
    </main>
  );
}

export default App;
