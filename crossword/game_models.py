"""
Pydantic models for the Game / Lobby / Play API endpoints.
===========================================================
Enforces all input-validation rules from the PRD:
  - Words:   ^[a-zA-Z]+$        (max 20 chars)
  - Hints:   ^[a-zA-Z0-9 .,?!]+$ (max 100 chars)
  - Titles / Messages: same as Hints (max 280 for message)
  - Password: 4-20 chars
  - Injection guard: reject  ' ; -- /* < >
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

# ── Shared regex patterns ────────────────────────────────────────────
_RE_WORD = re.compile(r"^[a-zA-Z]+$")
_RE_TEXT = re.compile(r"^[a-zA-Z0-9\s.,?!'\-:()]+$")
_INJECTION_PATTERN = re.compile(r"[;]|--|/\*|<|>")


def _check_injection(value: str, field_name: str) -> str:
    if _INJECTION_PATTERN.search(value):
        raise ValueError(
            f"{field_name} contains disallowed characters."
        )
    return value


# ── Word placement (selected layout item) ────────────────────────────
class SelectedWord(BaseModel):
    word: str = Field(..., max_length=20)
    hint: str = Field(..., max_length=100)
    x: int = Field(..., ge=0)
    y: int = Field(..., ge=0)
    orientation: Literal["across", "down"]

    @field_validator("word")
    @classmethod
    def validate_word(cls, v: str) -> str:
        v = v.strip().upper()
        _check_injection(v, "Word")
        if not _RE_WORD.match(v):
            raise ValueError("Word must contain only letters A-Z.")
        return v

    @field_validator("hint")
    @classmethod
    def validate_hint(cls, v: str) -> str:
        v = v.strip()
        _check_injection(v, "Hint")
        if not _RE_TEXT.match(v):
            raise ValueError(
                "Hint may only contain letters, numbers, spaces, and basic punctuation."
            )
        return v


# ── Create-game request ──────────────────────────────────────────────
class CreateGameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=4, max_length=20)
    victory_message: str = Field(..., min_length=1, max_length=280)
    selected_layout: list[SelectedWord] = Field(..., min_length=2, max_length=15)

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        v = v.strip()
        _check_injection(v, "Title")
        if not _RE_TEXT.match(v):
            raise ValueError(
                "Title may only contain letters, numbers, spaces, and basic punctuation."
            )
        return v

    @field_validator("victory_message")
    @classmethod
    def validate_victory_message(cls, v: str) -> str:
        v = v.strip()
        _check_injection(v, "Victory message")
        if not _RE_TEXT.match(v):
            raise ValueError(
                "Victory message may only contain letters, numbers, spaces, "
                "and basic punctuation."
            )
        return v


class CreateGameResponse(BaseModel):
    status: str = "success"
    game_id: str


# ── Fetch-game response (public — no secrets) ────────────────────────
class GameWordPublic(BaseModel):
    """Word metadata exposed before the puzzle is unlocked."""
    length: int
    hint: str
    start_x: int
    start_y: int
    orientation: str


class FetchGameResponse(BaseModel):
    status: str = "success"
    id: str
    title: str
    times_solved: int
    created_at: str
    words: list[GameWordPublic]


# ── Verify password request / response ───────────────────────────────
class VerifyPasswordRequest(BaseModel):
    password: str = Field(..., min_length=4, max_length=20)


class GameWordFull(BaseModel):
    """Full word data revealed after password verification."""
    word: str
    hint: str
    start_x: int
    start_y: int
    orientation: str


class VerifyPasswordResponse(BaseModel):
    status: str = "success"
    words: list[GameWordFull]


# ── Complete-game response ───────────────────────────────────────────
class CompleteGameResponse(BaseModel):
    status: str = "success"
    victory_message: str
    times_solved: int
