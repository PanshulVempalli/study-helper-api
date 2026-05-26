from fastapi import FastAPI, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from openai import OpenAI
from dotenv import load_dotenv
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
import os
import time
import logging

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("study-helper-api")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
client = None
if OPENAI_API_KEY:
    try:
        client = OpenAI(api_key=OPENAI_API_KEY)
    except Exception as e:
        logger.warning("OpenAI client init failed: %s", e)
        client = None

app = FastAPI(title="Study Helper API")

# Rate limiter (10 requests per minute per IP)
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


class NotesRequest(BaseModel):
    notes: str


# Simple in-memory TTL cache for responses
_CACHE = {}
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "300"))


def cache_get(key: str):
    item = _CACHE.get(key)
    if not item:
        return None
    value, ts = item
    if time.time() - ts > CACHE_TTL:
        del _CACHE[key]
        return None
    return value


def cache_set(key: str, value):
    _CACHE[key] = (value, time.time())


def verify_service_api_key(x_api_key: str | None = Header(None)):
    expected = os.getenv("SERVICE_API_KEY")
    if not expected:
        # if no service key set, allow (development)
        logger.warning("SERVICE_API_KEY not set; skipping API key verification")
        return True
    if x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return True


@app.middleware("http")
async def log_requests(request: Request, call_next):
    logger.info(f"Incoming request: {request.method} {request.url}")
    start = time.time()
    response = await call_next(request)
    duration = time.time() - start
    logger.info(f"Completed {request.method} {request.url} in {duration:.3f}s")
    return response


@app.get("/")
def home():
    return {"message": "Study Helper API is running"}


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/summarize")
@limiter.limit("10/minute")
def summarize_notes(request: Request, data: NotesRequest, _: bool = Depends(verify_service_api_key)):
    key = f"summarize:{hash(data.notes)}"
    cached = cache_get(key)
    if cached:
        return {"summary": cached, "cached": True}

    prompt = f"""
    Summarize these study notes clearly for a student:\n\n    {data.notes}
    """

    if client is None:
        raise HTTPException(status_code=500, detail="OpenAI API key not configured. Set OPENAI_API_KEY in environment or .env file.")

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}],
    )

    summary = response.choices[0].message.content
    cache_set(key, summary)
    return {"summary": summary}


@app.post("/flashcards")
@limiter.limit("10/minute")
def generate_flashcards(request: Request, data: NotesRequest, _: bool = Depends(verify_service_api_key)):
    key = f"flashcards:{hash(data.notes)}"
    cached = cache_get(key)
    if cached:
        return {"flashcards": cached, "cached": True}

    prompt = f"""
    Create 5 flashcards from these notes.\n\n    Format:\n    Question:\n    Answer:\n\n    Notes:\n    {data.notes}
    """

    if client is None:
        raise HTTPException(status_code=500, detail="OpenAI API key not configured. Set OPENAI_API_KEY in environment or .env file.")

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}],
    )

    flashcards = response.choices[0].message.content
    cache_set(key, flashcards)
    return {"flashcards": flashcards}


@app.post("/quiz")
@limiter.limit("10/minute")
def generate_quiz(request: Request, data: NotesRequest, _: bool = Depends(verify_service_api_key)):
    key = f"quiz:{hash(data.notes)}"
    cached = cache_get(key)
    if cached:
        return {"quiz": cached, "cached": True}

    prompt = f"""
    Create 5 multiple-choice quiz questions from these notes.\n\n    Include:\n    - Question\n    - 4 options\n    - Correct answer\n\n    Notes:\n    {data.notes}
    """

    if client is None:
        raise HTTPException(status_code=500, detail="OpenAI API key not configured. Set OPENAI_API_KEY in environment or .env file.")

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}],
    )

    quiz = response.choices[0].message.content
    cache_set(key, quiz)
    return {"quiz": quiz}
