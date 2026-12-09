from fastapi import FastAPI

app = FastAPI(title="Final Project", version="0.1.0")


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "FastAPI is running"}
