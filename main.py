import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.requests import Request

from auth.routes import router as auth_router
from catalog.admin_courses import router as admin_courses_router
from catalog.admin_quizzes import router as admin_quizzes_router
from catalog.ai_quizzes import router as ai_quizzes_router
from catalog.attempts import router as attempts_router
from catalog.dashboard import router as dashboard_router
from catalog.routes import router as catalog_router
from database import Db, create_database_engine


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = create_database_engine()
    app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="Учебная платформа", version="0.1.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(admin_courses_router)
app.include_router(admin_quizzes_router)
app.include_router(catalog_router)
app.include_router(attempts_router)
app.include_router(dashboard_router)
app.include_router(ai_quizzes_router)


@app.exception_handler(RequestValidationError)
async def validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Validation errors can include the raw password or token in the input.
    details = [
        {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": details})


@app.get(
    "/",
    response_model=dict[str, str],
    responses={307: {"description": "Open the public course catalog in a browser"}},
)
async def root(request: Request) -> Response:
    headers = {"Vary": "Sec-Fetch-Mode"}
    if request.headers.get("sec-fetch-mode") == "navigate":
        return RedirectResponse("/courses", headers=headers)
    return JSONResponse(
        {"message": "FastAPI is running", "catalog": "/courses", "docs": "/docs"},
        headers=headers,
    )


@app.get("/health/db", responses={503: {"description": "Database unavailable"}})
async def database_health(session: Db) -> dict[str, str]:
    try:
        async with asyncio.timeout(3):
            await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ok"}
