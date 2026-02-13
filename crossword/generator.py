"""
Cross Heart — Crossword Generator
===================================
Randomised back-tracking algorithm that produces up to 20 distinct,
compact, fully-connected crossword layouts from a word list.

Results are cached in the in-memory LRU cache keyed by the
normalised word list + grid constraints.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Optional

from .cache import generator_cache
from .models import (
    GenerateResponse,
    Layout,
    LayoutDimensions,
    WordPlacement,
)

# ── Constants ────────────────────────────────────────────────────────
ACROSS = "across"
DOWN = "down"
TIMEOUT_SECONDS = 3.0


# ── Data structures ──────────────────────────────────────────────────
@dataclass
class PlacedWord:
    word: str
    x: int  # column of first letter
    y: int  # row of first letter
    direction: str  # ACROSS or DOWN

    @property
    def cells(self) -> list[tuple[int, int, str]]:
        """Return list of (col, row, char) for every letter."""
        result: list[tuple[int, int, str]] = []
        for i, ch in enumerate(self.word):
            if self.direction == ACROSS:
                result.append((self.x + i, self.y, ch))
            else:
                result.append((self.x, self.y + i, ch))
        return result


@dataclass
class Grid:
    """Sparse grid backed by a dict for fast look-ups."""

    cells: dict[tuple[int, int], str] = field(default_factory=dict)
    placed: list[PlacedWord] = field(default_factory=list)

    # ── helpers ──────────────────────────────────────────────────────
    def get(self, x: int, y: int) -> Optional[str]:
        return self.cells.get((x, y))

    def copy(self) -> "Grid":
        return Grid(cells=dict(self.cells), placed=list(self.placed))

    # ── bounding box ─────────────────────────────────────────────────
    def bounding_box(self) -> tuple[int, int, int, int]:
        """Return (min_x, min_y, max_x, max_y)."""
        if not self.cells:
            return (0, 0, 0, 0)
        xs = [c[0] for c in self.cells]
        ys = [c[1] for c in self.cells]
        return min(xs), min(ys), max(xs), max(ys)

    def dimensions(self) -> tuple[int, int]:
        min_x, min_y, max_x, max_y = self.bounding_box()
        return max_x - min_x + 1, max_y - min_y + 1

    # ── placement validation ─────────────────────────────────────────
    def can_place(
        self,
        word: str,
        x: int,
        y: int,
        direction: str,
        max_w: int,
        max_h: int,
    ) -> bool:
        """Check if *word* can legally occupy (x,y) in *direction*."""
        length = len(word)

        # Bounds check
        if direction == ACROSS:
            end_x, end_y = x + length - 1, y
        else:
            end_x, end_y = x, y + length - 1

        # We allow negative coordinates (we'll normalise later), but the
        # *span* must not exceed the grid constraints.
        min_bx, min_by, max_bx, max_by = self.bounding_box()
        prospective_min_x = min(min_bx, x)
        prospective_min_y = min(min_by, y)
        prospective_max_x = max(max_bx, end_x)
        prospective_max_y = max(max_by, end_y)
        if prospective_max_x - prospective_min_x + 1 > max_w:
            return False
        if prospective_max_y - prospective_min_y + 1 > max_h:
            return False

        has_intersection = False

        for i, ch in enumerate(word):
            if direction == ACROSS:
                cx, cy = x + i, y
            else:
                cx, cy = x, y + i

            existing = self.get(cx, cy)

            if existing is not None:
                if existing != ch:
                    return False  # collision
                has_intersection = True
            else:
                # ── Adjacency / isolation checks ─────────────────────
                # Cells *beside* this letter (perpendicular) must be empty
                # unless they belong to the intersecting word at exactly
                # that crossing point.
                if direction == ACROSS:
                    for adj_y in (cy - 1, cy + 1):
                        if self.get(cx, adj_y) is not None:
                            return False  # parallel adjacency
                else:
                    for adj_x in (cx - 1, cx + 1):
                        if self.get(adj_x, cy) is not None:
                            return False  # parallel adjacency

        # Check the cell *before* the first letter and *after* the last
        if direction == ACROSS:
            if self.get(x - 1, y) is not None:
                return False
            if self.get(x + length, y) is not None:
                return False
        else:
            if self.get(x, y - 1) is not None:
                return False
            if self.get(x, y + length) is not None:
                return False

        # The first word gets a free pass on intersections; every subsequent
        # word MUST cross at least one existing word.
        if self.placed and not has_intersection:
            return False

        return True

    def place(self, word: str, x: int, y: int, direction: str) -> None:
        pw = PlacedWord(word=word, x=x, y=y, direction=direction)
        for cx, cy, ch in pw.cells:
            self.cells[(cx, cy)] = ch
        self.placed.append(pw)


# ── Connectivity check (BFS) ────────────────────────────────────────
def _is_connected(grid: Grid) -> bool:
    if len(grid.placed) <= 1:
        return True
    all_cells = set(grid.cells.keys())
    visited: set[tuple[int, int]] = set()
    queue = [next(iter(all_cells))]
    visited.add(queue[0])
    while queue:
        cx, cy = queue.pop()
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if (nx, ny) in all_cells and (nx, ny) not in visited:
                visited.add((nx, ny))
                queue.append((nx, ny))
    return visited == all_cells


# ── Compactness scoring ──────────────────────────────────────────────
def _compactness_score(grid: Grid) -> float:
    """
    Score in [0, 1].  Higher = more compact / squarish.
    """
    w, h = grid.dimensions()
    area = w * h
    if area == 0:
        return 0.0
    filled = len(grid.cells)
    fill_ratio = filled / area  # how full the bounding box is
    aspect = min(w, h) / max(w, h)  # 1.0 = perfect square
    return round(0.6 * fill_ratio + 0.4 * aspect, 4)


# ── Normalise coordinates to start at (0, 0) ────────────────────────
def _normalise(grid: Grid) -> Grid:
    min_x, min_y, _, _ = grid.bounding_box()
    new_cells: dict[tuple[int, int], str] = {}
    for (cx, cy), ch in grid.cells.items():
        new_cells[(cx - min_x, cy - min_y)] = ch
    new_placed: list[PlacedWord] = []
    for pw in grid.placed:
        new_placed.append(
            PlacedWord(
                word=pw.word,
                x=pw.x - min_x,
                y=pw.y - min_y,
                direction=pw.direction,
            )
        )
    return Grid(cells=new_cells, placed=new_placed)


# ── Find possible intersection spots ────────────────────────────────
def _find_intersections(
    word: str,
    grid: Grid,
    max_w: int,
    max_h: int,
) -> list[tuple[int, int, str]]:
    """
    Return a shuffled list of (x, y, direction) where *word* can legally
    be placed on *grid*.
    """
    spots: list[tuple[int, int, str]] = []

    for placed_word in grid.placed:
        for pi, pch in enumerate(placed_word.word):
            for wi, wch in enumerate(word):
                if pch != wch:
                    continue
                # Compute the anchor position for *word* so that
                # word[wi] overlaps placed_word[pi].
                if placed_word.direction == ACROSS:
                    # placed letter is at (placed_word.x + pi, placed_word.y)
                    # new word must go DOWN so that word[wi] lands there
                    ix = placed_word.x + pi
                    iy = placed_word.y - wi
                    new_dir = DOWN
                else:
                    # placed letter is at (placed_word.x, placed_word.y + pi)
                    # new word must go ACROSS
                    ix = placed_word.x - wi
                    iy = placed_word.y + pi
                    new_dir = ACROSS

                if grid.can_place(word, ix, iy, new_dir, max_w, max_h):
                    spots.append((ix, iy, new_dir))

    random.shuffle(spots)
    return spots


# ── Duplicate layout detection ───────────────────────────────────────
def _layout_signature(grid: Grid) -> frozenset[tuple[str, int, int, str]]:
    ng = _normalise(grid)
    return frozenset(
        (pw.word, pw.x, pw.y, pw.direction) for pw in ng.placed
    )


# ── Recursive solver ────────────────────────────────────────────────
def _solve(
    grid: Grid,
    remaining: list[str],
    max_w: int,
    max_h: int,
    results: list[Grid],
    seen: set[frozenset],
    max_layouts: int,
    deadline: float,
) -> None:
    if time.time() > deadline:
        return
    if len(results) >= max_layouts:
        return

    if not remaining:
        # All words placed — validate and store
        if not _is_connected(grid):
            return
        sig = _layout_signature(grid)
        if sig in seen:
            return
        seen.add(sig)
        results.append(grid.copy())
        return

    word = remaining[0]
    rest = remaining[1:]

    spots = _find_intersections(word, grid, max_w, max_h)

    for x, y, direction in spots:
        if time.time() > deadline or len(results) >= max_layouts:
            return
        new_grid = grid.copy()
        new_grid.place(word, x, y, direction)
        _solve(new_grid, rest, max_w, max_h, results, seen, max_layouts, deadline)


# ── Cache key for a generate request ─────────────────────────────────
def _generate_cache_key(
    words: list[str], max_width: int, max_height: int, max_layouts: int
) -> str:
    """Deterministic key from sorted word list + constraints."""
    canonical = json.dumps(
        {"w": sorted(words), "mw": max_width, "mh": max_height, "ml": max_layouts},
        sort_keys=True,
    )
    return "gen:" + hashlib.sha256(canonical.encode()).hexdigest()[:24]


# ── Public entry point ───────────────────────────────────────────────
def generate_crossword(
    words: list[str],
    max_width: int = 20,
    max_height: int = 20,
    max_layouts: int = 20,
) -> GenerateResponse:
    """
    Generate up to *max_layouts* distinct crossword layouts.

    Results are cached in the in-memory LRU generator cache.
    Raises ValueError when no valid layout can be produced.
    """
    if len(words) < 2:
        raise ValueError("Minimum 2 words required.")

    # ── Check cache first ────────────────────────────────────────
    cache_key = _generate_cache_key(words, max_width, max_height, max_layouts)
    cached = generator_cache.get(cache_key)
    if cached is not None:
        return cached

    deadline = time.time() + TIMEOUT_SECONDS
    results: list[Grid] = []
    seen: set[frozenset] = set()

    # We run multiple attempts with different shuffles to maximise variety.
    attempts = 0
    max_attempts = 60  # generous upper bound; deadline will cut us short

    while len(results) < max_layouts and attempts < max_attempts:
        if time.time() > deadline:
            break
        attempts += 1

        # ── Sort longest-first then shuffle slightly ─────────────
        ordered = sorted(words, key=lambda w: -len(w))
        # Keep the longest word first, shuffle the rest
        first_word = ordered[0]
        rest_words = ordered[1:]
        random.shuffle(rest_words)

        grid = Grid()
        # Place first word horizontally at origin
        grid.place(first_word, 0, 0, ACROSS)

        _solve(
            grid,
            rest_words,
            max_width,
            max_height,
            results,
            seen,
            max_layouts,
            deadline,
        )

    if not results:
        raise ValueError(
            "Words cannot be connected. They may share no common letters "
            "or no valid layout exists within the grid constraints."
        )

    # ── Build response ───────────────────────────────────────────
    layouts: list[Layout] = []
    for idx, grid in enumerate(results, start=1):
        ng = _normalise(grid)
        w, h = ng.dimensions()
        score = _compactness_score(ng)
        placements = [
            WordPlacement(word=pw.word, x=pw.x, y=pw.y, direction=pw.direction)
            for pw in ng.placed
        ]
        layouts.append(
            Layout(
                id=idx,
                score=score,
                dimensions=LayoutDimensions(width=w, height=h),
                words=placements,
            )
        )

    # Sort by compactness (best first), discard excessively spindly ones
    layouts.sort(key=lambda l: l.score, reverse=True)

    # Spindly filter: discard layouts whose aspect ratio < 0.2
    layouts = [
        l
        for l in layouts
        if min(l.dimensions.width, l.dimensions.height)
        / max(l.dimensions.width, l.dimensions.height)
        >= 0.2
    ]

    # Re-number IDs after filtering
    for i, l in enumerate(layouts, start=1):
        l.id = i

    response = GenerateResponse(
        status="success",
        total_layouts=len(layouts),
        layouts=layouts,
    )

    # ── Store in cache ───────────────────────────────────────────
    generator_cache.put(cache_key, response)

    return response
