from fastapi import FastAPI

app = FastAPI(title="ms-ai-hub")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
