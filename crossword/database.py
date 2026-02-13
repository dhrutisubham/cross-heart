"""
PostgreSQL database layer for Valentine's Crossword.
=====================================================
Handles schema initialisation, game CRUD, and atomic updates.
All queries use parameterised placeholders (%s) to prevent SQL injection.

Credentials are loaded from environment variables (see .env.example).

Integrates with the in-memory LRU cache (cache-aside pattern):
  - Reads check the cache first, fall back to DB, then populate cache.
  - Writes invalidate the relevant cache keys.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from typing import Generator, Optional

import bcrypt
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

from .cache import game_cache

# ── Load .env file (if present) ─────────────────────────────────────
load_dotenv()


# ── Build connection parameters from environment ────────────────────
def _get_dsn() -> str:
    """
    Return a PostgreSQL connection string.
    Prefers DATABASE_URL if set; otherwise assembles from individual vars.
    """
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    db = os.getenv("POSTGRES_DB", "valentines_crossword")
    user = os.getenv("POSTGRES_USER", "postgres")
    pw = os.getenv("POSTGRES_PASSWORD", "")
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


# ── Connection helper ────────────────────────────────────────────────
@contextmanager
def _get_conn() -> Generator[psycopg2.extensions.connection, None, None]:
    conn = psycopg2.connect(_get_dsn())
    conn.autocommit = False
    try:
        yield conn
    finally:
        conn.close()


def _dict_row(cursor: psycopg2.extensions.cursor) -> list[dict]:
    """Convert cursor results to a list of dicts."""
    cols = [desc[0] for desc in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def _dict_one(cursor: psycopg2.extensions.cursor) -> Optional[dict]:
    """Fetch one row as a dict, or None."""
    row = cursor.fetchone()
    if row is None:
        return None
    cols = [desc[0] for desc in cursor.description]
    return dict(zip(cols, row))


# ── Schema bootstrap ────────────────────────────────────────────────
def init_db() -> None:
    """Create tables if they don't exist yet."""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS games (
                id                  TEXT PRIMARY KEY,
                title               TEXT NOT NULL,
                lobby_password_hash TEXT NOT NULL,
                victory_message     TEXT NOT NULL,
                times_solved        INTEGER DEFAULT 0,
                created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS game_words (
                id          TEXT PRIMARY KEY,
                game_id     TEXT NOT NULL,
                word        TEXT NOT NULL,
                hint        TEXT NOT NULL,
                start_x     INTEGER NOT NULL,
                start_y     INTEGER NOT NULL,
                orientation TEXT CHECK(orientation IN ('across', 'down')) NOT NULL,
                FOREIGN KEY(game_id) REFERENCES games(id) ON DELETE CASCADE
            );
            """
        )
        conn.commit()


# ── Password hashing ────────────────────────────────────────────────
def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


# ── Create game (transactional) ─────────────────────────────────────
def create_game(
    title: str,
    password: str,
    victory_message: str,
    selected_layout: list[dict],
) -> str:
    """
    Insert a new game and its word placements inside a transaction.
    Returns the newly created ``game_id``.
    """
    game_id = str(uuid.uuid4())
    pw_hash = hash_password(password)

    with _get_conn() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                """
                INSERT INTO games (id, title, lobby_password_hash, victory_message)
                VALUES (%s, %s, %s, %s)
                """,
                (game_id, title, pw_hash, victory_message),
            )

            for item in selected_layout:
                cur.execute(
                    """
                    INSERT INTO game_words
                        (id, game_id, word, hint, start_x, start_y, orientation)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        str(uuid.uuid4()),
                        game_id,
                        item["word"].upper(),
                        item["hint"],
                        item["x"],
                        item["y"],
                        item["orientation"],
                    ),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return game_id


# ── Cache key helpers ────────────────────────────────────────────────
def _game_key(game_id: str) -> str:
    return f"game:{game_id}"


def _words_key(game_id: str) -> str:
    return f"words:{game_id}"


# ── Fetch game (public info — no secrets) ────────────────────────────
def fetch_game(game_id: str) -> Optional[dict]:
    """
    Return public game data.  **Never** includes password hash or
    victory message.  Word answers are replaced with their length
    so the frontend cannot cheat via network inspector.

    Uses the LRU cache (cache-aside).
    """
    cache_key = _game_key(game_id)
    cached = game_cache.get(cache_key)
    if cached is not None:
        return cached

    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, title, times_solved, created_at FROM games WHERE id = %s",
            (game_id,),
        )
        row = _dict_one(cur)
        if row is None:
            return None

        cur.execute(
            """
            SELECT word, hint, start_x, start_y, orientation
            FROM game_words
            WHERE game_id = %s
            """,
            (game_id,),
        )
        words = _dict_row(cur)

    # Convert created_at to string for JSON serialisation
    created_at = row["created_at"]
    if hasattr(created_at, "isoformat"):
        created_at = created_at.isoformat()

    result = {
        "id": row["id"],
        "title": row["title"],
        "times_solved": row["times_solved"],
        "created_at": created_at,
        "words": [
            {
                "length": len(w["word"]),
                "hint": w["hint"],
                "start_x": w["start_x"],
                "start_y": w["start_y"],
                "orientation": w["orientation"],
            }
            for w in words
        ],
    }
    game_cache.put(cache_key, result)
    return result


# ── Verify lobby password ───────────────────────────────────────────
def verify_lobby_password(game_id: str, password: str) -> bool:
    """Return True if *password* matches the stored hash."""
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT lobby_password_hash FROM games WHERE id = %s",
            (game_id,),
        )
        row = _dict_one(cur)
    if row is None:
        return False
    return verify_password(password, row["lobby_password_hash"])


# ── Fetch words with answers (after password verified) ───────────────
def fetch_game_words(game_id: str) -> Optional[list[dict]]:
    """Return full word data *including* the answer text.  Cached."""
    cache_key = _words_key(game_id)
    cached = game_cache.get(cache_key)
    if cached is not None:
        return cached

    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT word, hint, start_x, start_y, orientation
            FROM game_words
            WHERE game_id = %s
            """,
            (game_id,),
        )
        words = _dict_row(cur)
    if not words:
        return None
    result = [
        {
            "word": w["word"],
            "hint": w["hint"],
            "start_x": w["start_x"],
            "start_y": w["start_y"],
            "orientation": w["orientation"],
        }
        for w in words
    ]
    game_cache.put(cache_key, result)
    return result


# ── Complete game (atomic increment + return message) ────────────────
def complete_game(game_id: str) -> Optional[str]:
    """
    Increment ``times_solved`` and return the victory message.
    Returns ``None`` if the game does not exist.

    Invalidates the public-game cache entry because
    ``times_solved`` has changed.
    """
    with _get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE games SET times_solved = times_solved + 1 WHERE id = %s",
            (game_id,),
        )
        cur.execute(
            "SELECT victory_message FROM games WHERE id = %s",
            (game_id,),
        )
        row = _dict_one(cur)
        conn.commit()

    # Invalidate stale cached public data (times_solved changed)
    game_cache.delete(_game_key(game_id))

    if row is None:
        return None
    return row["victory_message"]
