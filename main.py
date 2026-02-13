"""
Valentine's Crossword Generator — FastAPI Application
=====================================================
Run with:  uvicorn main:app --reload

Features:
  - Crossword layout generation (cached, LRU 192 MB)
  - Game CRUD with PostgreSQL (query results cached, LRU 64 MB)
  - IP-based sliding-window rate limiting

Database credentials are loaded from environment variables.
See .env.example for the required configuration.
"""

import asyncio

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from crossword.cache import game_cache, generator_cache
from crossword.database import (
    complete_game,
    create_game,
    fetch_game,
    fetch_game_words,
    init_db,
    verify_lobby_password,
)
from crossword.game_models import (
    CompleteGameResponse,
    CreateGameRequest,
    CreateGameResponse,
    FetchGameResponse,
    VerifyPasswordRequest,
    VerifyPasswordResponse,
)
from crossword.generator import generate_crossword
from crossword.models import ErrorResponse, GenerateRequest, GenerateResponse
from crossword.rate_limiter import RateLimitMiddleware, cleanup_rate_limiter

app = FastAPI(
    title="Valentine's Crossword Generator",
    version="0.3.0",
    description=(
        "Generate crossword layouts, create shareable puzzle games, "
        "and let recipients solve them to reveal a secret message."
    ),
)

# ── Middleware (order matters: rate limiter runs first) ───────────────
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Background task: periodic cleanup of rate-limiter buckets ────────
async def _periodic_cleanup() -> None:
    """Run every 60 s to free stale IP sliding-window entries."""
    while True:
        await asyncio.sleep(60)
        cleanup_rate_limiter()


# ── Startup ──────────────────────────────────────────────────────────
@app.on_event("startup")
def on_startup() -> None:
    init_db()
    asyncio.get_event_loop().create_task(_periodic_cleanup())


# ══════════════════════════════════════════════════════════════════════
#  CROSSWORD GENERATOR  (existing)
# ══════════════════════════════════════════════════════════════════════
@app.post(
    "/api/generate",
    response_model=GenerateResponse,
    responses={400: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    summary="Generate crossword layouts",
    tags=["Generator"],
)
async def generate(req: GenerateRequest) -> GenerateResponse:
    """Accept a word list and return up to *max_layouts* crossword grids."""
    try:
        return generate_crossword(
            words=req.words,
            max_width=req.max_width,
            max_height=req.max_height,
            max_layouts=req.max_layouts,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ══════════════════════════════════════════════════════════════════════
#  GAME CRUD
# ══════════════════════════════════════════════════════════════════════

# ── B. Create game ───────────────────────────────────────────────────
@app.post(
    "/api/games",
    response_model=CreateGameResponse,
    status_code=201,
    summary="Finalize & create a new puzzle game",
    tags=["Games"],
)
async def api_create_game(req: CreateGameRequest) -> CreateGameResponse:
    """
    Persist the selected layout, password, and victory message.
    Returns the new ``game_id`` used in the shareable link.
    """
    try:
        game_id = create_game(
            title=req.title,
            password=req.password,
            victory_message=req.victory_message,
            selected_layout=[w.model_dump() for w in req.selected_layout],
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return CreateGameResponse(game_id=game_id)


# ── C. Fetch game (public, no secrets) ───────────────────────────────
@app.get(
    "/api/games/{game_id}",
    response_model=FetchGameResponse,
    summary="Get public game info (no answers or password)",
    tags=["Games"],
)
async def api_fetch_game(game_id: str) -> FetchGameResponse:
    data = fetch_game(game_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Game not found.")
    return FetchGameResponse(**data)


# ── D. Verify lobby password ────────────────────────────────────────
@app.post(
    "/api/games/{game_id}/verify",
    response_model=VerifyPasswordResponse,
    summary="Verify password and unlock the puzzle words",
    tags=["Games"],
)
async def api_verify_password(
    game_id: str, req: VerifyPasswordRequest
) -> VerifyPasswordResponse:
    if not verify_lobby_password(game_id, req.password):
        raise HTTPException(status_code=403, detail="Incorrect password.")
    words = fetch_game_words(game_id)
    if words is None:
        raise HTTPException(status_code=404, detail="Game not found.")
    return VerifyPasswordResponse(words=words)


# ── E. Complete game ────────────────────────────────────────────────
@app.post(
    "/api/games/{game_id}/complete",
    response_model=CompleteGameResponse,
    summary="Mark puzzle as solved, return victory message",
    tags=["Games"],
)
async def api_complete_game(game_id: str) -> CompleteGameResponse:
    victory_msg = complete_game(game_id)
    if victory_msg is None:
        raise HTTPException(status_code=404, detail="Game not found.")
    # Re-fetch updated count
    data = fetch_game(game_id)
    return CompleteGameResponse(
        victory_message=victory_msg,
        times_solved=data["times_solved"] if data else 0,
    )


# ══════════════════════════════════════════════════════════════════════
#  DIAGNOSTICS
# ══════════════════════════════════════════════════════════════════════
@app.get(
    "/api/cache/stats",
    summary="In-memory LRU cache statistics",
    tags=["Diagnostics"],
)
async def api_cache_stats():
    return {
        "game_cache": game_cache.stats(),
        "generator_cache": generator_cache.stats(),
    }


# ── Pages & Static files ─────────────────────────────────────────────
@app.get("/", include_in_schema=False)
async def page_create():
    """Creation wizard."""
    return FileResponse("static/index.html")


@app.get("/play/{game_id}", include_in_schema=False)
async def page_play(game_id: str):
    """Recipient solve page.  The game_id is read client-side from the URL."""
    return FileResponse("static/play.html")


@app.get("/victory/{game_id}", include_in_schema=False)
async def page_victory(game_id: str):
    """Victory page shown after solving.  Data is passed via sessionStorage."""
    return FileResponse("static/victory.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
