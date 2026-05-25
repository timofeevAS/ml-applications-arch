from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import router as api_router

BASE_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"
FRONTEND_INDEX = FRONTEND_DIST_DIR / "index.html"

# NOTE: to run this application in basic way use:
#  uvicorn app.main:app --reload
#
#  pwd: /ml-applications-arch/backend/...
app = FastAPI(
    title="Backend Service",
    version="0.1.0",
)

app.include_router(api_router, prefix="/api")


@app.get("/api/{full_path:path}", include_in_schema=False)
def api_not_found(full_path: str):
    _ = full_path
    raise HTTPException(status_code=404, detail="API endpoint was not found.")


if FRONTEND_INDEX.exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"

    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str = ""):
        _ = full_path
        return FileResponse(FRONTEND_INDEX)
