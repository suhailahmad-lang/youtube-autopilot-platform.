from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.auth import router as auth_router
from app.candidates_api import router as candidates_router
from app.channels import router as channels_router
from app.channel_profiles import router as channel_profiles_router
from app.config import get_settings
from app.db.session import database_is_ready
from app.media_api import router as media_router
from app.youtube_oauth import router as youtube_oauth_router
from app.youtube_analytics import router as youtube_analytics_router
from app.topic_research import router as topic_research_router
from app.content_calendar_api import router as content_calendar_router, portfolio_calendar_router
from app.portfolio_orchestration import router as portfolio_orchestration_router
from app.channel_automation import router as channel_automation_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Approval-gated multi-channel video production operations API.",
)
app.include_router(auth_router)
app.include_router(channels_router)
app.include_router(channel_profiles_router)
app.include_router(youtube_oauth_router)
app.include_router(youtube_analytics_router)
app.include_router(topic_research_router)
app.include_router(content_calendar_router)
app.include_router(portfolio_calendar_router)
app.include_router(portfolio_orchestration_router)
app.include_router(channel_automation_router)
app.include_router(candidates_router)
app.include_router(media_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


@app.get("/health/live", tags=["operations"])
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", tags=["operations"])
def readiness():
    if not database_is_ready():
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "dependency": "database"},
        )
    return {"status": "ready", "dependency": "database"}
