"""Pydantic models for crossword generator input/output."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


# ── Request ──────────────────────────────────────────────────────────
class GenerateRequest(BaseModel):
    """Payload sent by the frontend to request crossword layouts."""

    words: list[str] = Field(
        ...,
        min_length=2,
        max_length=15,
        examples=[["LOVE", "DATE", "CHOCOLATE", "HEART", "ROMANCE"]],
        description="List of 2-15 uppercase words (A-Z only).",
    )
    max_width: int = Field(default=20, ge=5, le=40)
    max_height: int = Field(default=20, ge=5, le=40)
    max_layouts: int = Field(
        default=20,
        ge=1,
        le=20,
        description="Maximum number of distinct layouts to generate.",
    )

    @field_validator("words", mode="before")
    @classmethod
    def normalise_words(cls, v: list[str]) -> list[str]:
        """Upper-case, strip whitespace, remove duplicates, validate chars."""
        seen: set[str] = set()
        cleaned: list[str] = []
        for raw in v:
            w = raw.strip().upper()
            if not w:
                continue
            if not w.isalpha():
                raise ValueError(f"Word '{w}' contains non-alphabetic characters.")
            if w not in seen:
                seen.add(w)
                cleaned.append(w)
        if len(cleaned) < 2:
            raise ValueError("At least 2 unique words are required.")
        return cleaned


# ── Response pieces ──────────────────────────────────────────────────
class WordPlacement(BaseModel):
    word: str
    x: int
    y: int
    direction: str  # "across" | "down"


class LayoutDimensions(BaseModel):
    width: int
    height: int


class Layout(BaseModel):
    id: int
    score: float = Field(description="Compactness score 0-1 (higher is better)")
    dimensions: LayoutDimensions
    words: list[WordPlacement]


class GenerateResponse(BaseModel):
    status: str = "success"
    total_layouts: int
    layouts: list[Layout]


class ErrorResponse(BaseModel):
    status: str = "error"
    message: str
