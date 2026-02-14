import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import config
import rag
import drive_sync
import cleanup

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


async def scheduled_sync():
    try:
        await drive_sync.sync_new_files()
    except Exception as e:
        logger.error(f"Scheduled sync failed: {e}")


async def scheduled_cleanup():
    try:
        await cleanup.remove_orphans()
    except Exception as e:
        logger.error(f"Scheduled cleanup failed: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await rag.init()
    scheduler.add_job(scheduled_sync, "interval", seconds=config.DRIVE_SYNC_INTERVAL)
    scheduler.add_job(scheduled_cleanup, "interval", seconds=config.CLEANUP_INTERVAL)
    scheduler.start()
    logger.info("App started — LightRAG initialized, scheduler running")
    yield
    # Shutdown
    scheduler.shutdown()
    await rag.shutdown()
    logger.info("App shut down")


app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory="templates")


class ChatRequest(BaseModel):
    question: str
    history: list[dict] = []


class ChatResponse(BaseModel):
    answer: str


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    answer = await rag.query(req.question, history=req.history)
    return ChatResponse(answer=answer or "No answer found.")


@app.post("/sync")
async def manual_sync():
    count = await drive_sync.sync_new_files()
    return {"synced": count}


@app.post("/cleanup")
async def manual_cleanup():
    count = await cleanup.remove_orphans()
    return {"removed": count}
