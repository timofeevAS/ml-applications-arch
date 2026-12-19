# ml-applications-arch
Study repository to implement project and correct flow for application using machine learning

## Run the full application

For a verified deployment, run `./deploy/deploy.sh`. It tests streaming and batch recovery in an isolated Compose project before updating the application.

For a direct start with container health checks only, run the following command.

```bash
docker compose -f docker-compose.app.yml up -d --build --wait
```

Open [localhost:8000](http://localhost:8000/). See [deployment instructions](deploy/README.md) for the demo dataset, historical import and manual setup.

## Frontend through backend

Build the frontend once before starting the backend:

```bash
cd frontend
npm install
npm run build
```

Then start the backend as usual. FastAPI serves the built SPA from `frontend/dist`,
while API routes stay under `/api`.



## CURRENT REAL TODO...

1) If batch worker dead and alive in future it will not mark job as failed :(
    2) Backend use kafka directly - not good
