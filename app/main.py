import os
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(
    title="CEZEL Native API",
    version="0.1.0",
    description="Private-first API foundation for the CEZEL AI ecosystem.",
)


class ChatRequest(BaseModel):
    core: Literal["AI-1", "AI-2", "AI-3"] = "AI-1"
    message: str = Field(min_length=1, max_length=12000)


def require_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("CEZEL_API_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="API authentication is not configured")
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing bearer token")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "cezel-native-api", "version": "0.1.0"}


@app.get("/internal/models", dependencies=[Depends(require_token)])
def models() -> dict[str, object]:
    return {
        "cores": [
            {"id": "AI-1", "role": "analysis, logic, mathematics and planning"},
            {"id": "AI-2", "role": "software, coding and engineering"},
            {"id": "AI-3", "role": "research, creativity and strategy"},
        ],
        "provider": os.getenv("CEZEL_MODEL_PROVIDER", "none"),
        "inference_ready": False,
    }


@app.post("/internal/chat", dependencies=[Depends(require_token)])
def chat(request: ChatRequest) -> dict[str, str]:
    # Never fake model output: require a real inference backend before enabling chat.
    raise HTTPException(
        status_code=503,
        detail="No inference model is configured. Connect an approved model backend before using chat.",
    )
