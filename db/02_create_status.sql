INSERT INTO batch_job_status (status)
SELECT 'created'
WHERE NOT EXISTS (
    SELECT 1 FROM batch_job_status WHERE status = 'created'
);

INSERT INTO batch_job_status (status)
SELECT 'progress'
WHERE NOT EXISTS (
    SELECT 1 FROM batch_job_status WHERE status = 'progress'
);

INSERT INTO batch_job_status (status)
SELECT 'done'
WHERE NOT EXISTS (
    SELECT 1 FROM batch_job_status WHERE status = 'done'
);

INSERT INTO batch_job_status (status)
SELECT 'error'
WHERE NOT EXISTS (
    SELECT 1 FROM batch_job_status WHERE status = 'error'
);