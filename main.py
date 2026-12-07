import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from database import create_database_engine


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = create_database_engine()
    app.state.db = engine
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="Final Project", version="0.1.0", lifespan=lifespan)


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "FastAPI is running"}


@app.get("/health/db", responses={503: {"description": "Database unavailable"}})
async def database_health(request: Request) -> dict[str, str]:
    try:
        async with asyncio.timeout(3):
            async with request.app.state.db.connect() as connection:
                await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ok"}
