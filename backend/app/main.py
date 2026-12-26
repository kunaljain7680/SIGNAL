from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.core.database import get_db
from app.api.endpoints import technologies, technology_candidates, auth, profile, recommendations, admin, telemetry, sources

app = FastAPI(title="SIGNAL Foundation API")

# The Phase 1 HTML dashboard is served separately by Python's local static server.
# Only the two documented local dashboard origins are allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-SIGNAL-ADMIN-TOKEN"],
)

@app.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    """Return 200 only when the application can reach PostgreSQL."""
    try:
        await db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:
        raise HTTPException(status_code=500, detail="Database connection failed")

app.include_router(
    technologies.router,
    prefix="/technologies",
    tags=["technologies"],
)
app.include_router(
    technology_candidates.router,
    prefix="/technology-candidates",
    tags=["technology-candidates"],
)
app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(profile.router, prefix="/me", tags=["profile"])
app.include_router(recommendations.router, prefix="/recommendations", tags=["recommendations"])
app.include_router(admin.router, prefix="/admin", tags=["admin"])
app.include_router(telemetry.router, prefix="/me", tags=["telemetry"])
app.include_router(sources.router, prefix="/sources", tags=["sources"])
