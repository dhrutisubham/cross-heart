# Valentine's Crossword

A web app that lets you create a crossword puzzle with a hidden love message, share it with someone special, and let them solve it to reveal your secret note.

## Features

- **Crossword Generator** — Generates up to 20 unique, valid crossword layouts from your word list using a randomised backtracking algorithm with connectivity checks.
- **Creation Wizard** — A guided 4-step flow: enter words & hints, pick a layout, add a title/password/victory message, and get a shareable link.
- **Interactive Solve Page** — Recipients enter the password, solve the crossword with full keyboard navigation (arrow keys, direction toggling at intersections), and see solved words lock in place with a chime sound and hearts pattern.
- **Victory Page** — A dedicated page that reveals the secret message with animations when the puzzle is completed, plus a CTA to create your own crossword.
- **Animated Landing Page** — A dark-themed hero section with a looping crossword demo (letters typed in, message revealed) and floating hearts canvas animation.
- **Progress Persistence** — Solver progress is saved to `localStorage` per game, so refreshing the page doesn't lose typed input.
- **In-Memory LRU Cache** — 256 MB total (64 MB for game data, 192 MB for generator results) with least-recently-used eviction.
- **IP-Based Rate Limiting** — Sliding-window counters per endpoint to prevent abuse.
- **PostgreSQL Database** — Stores games and words with parameterised queries and bcrypt password hashing. Credentials loaded from `.env`.

## Tech Stack

| Layer     | Technology                          |
|-----------|-------------------------------------|
| Backend   | Python, FastAPI, Uvicorn            |
| Database  | PostgreSQL (via `psycopg2`)         |
| Auth      | bcrypt password hashing             |
| Frontend  | Vanilla HTML/CSS/JavaScript         |
| Fonts     | Nunito (playful) + Dancing Script (handwriting) via Google Fonts |
| Animation | HTML5 Canvas (floating hearts), CSS keyframes, Web Audio API (chimes) |

## Project Structure

```
valentine's game/
├── main.py                  # FastAPI app — routes, middleware, startup
├── run.py                   # Launch script (handles special chars in path)
├── requirements.txt         # Python dependencies
├── crossword/
│   ├── generator.py         # Crossword layout generation algorithm
│   ├── models.py            # Pydantic models for generator API
│   ├── game_models.py       # Pydantic models for game CRUD API
│   ├── database.py          # PostgreSQL schema, CRUD, password hashing
│   ├── cache.py             # Thread-safe LRU cache with memory cap
│   └── rate_limiter.py      # IP-based sliding-window rate limiter
├── static/
│   ├── index.html           # Landing page + creation wizard
│   ├── play.html            # Interactive crossword solver
│   └── victory.html         # Victory message page
├── .env.example             # Environment variable template
├── test_api.py              # Generator endpoint tests
├── test_games.py            # Game CRUD endpoint tests
├── test_cache_ratelimit.py  # Cache & rate limiting tests
└── test_fullflow.py         # Full end-to-end integration test
```

## Getting Started

### Prerequisites

- Python 3.10+
- PostgreSQL 14+

### Install & Run

```bash
# Install dependencies
pip install -r requirements.txt

# Set up environment variables
cp .env.example .env
# Edit .env with your PostgreSQL credentials

# Create the database
psql -U postgres -c "CREATE DATABASE valentines_crossword;"

# Start the server
python run.py
```

The app will be running at **http://127.0.0.1:8000**.

### Environment Variables

| Variable            | Default                  | Description                      |
|---------------------|--------------------------|----------------------------------|
| `DATABASE_URL`      | —                        | Full PostgreSQL connection URL (overrides individual vars) |
| `POSTGRES_HOST`     | `localhost`              | Database host                    |
| `POSTGRES_PORT`     | `5432`                   | Database port                    |
| `POSTGRES_DB`       | `valentines_crossword`   | Database name                    |
| `POSTGRES_USER`     | `postgres`               | Database user                    |
| `POSTGRES_PASSWORD` | —                        | Database password                |

### Pages

| URL                     | Description                        |
|-------------------------|------------------------------------|
| `/`                     | Landing page + puzzle creation wizard |
| `/play/{game_id}`       | Solve page for a specific puzzle   |
| `/victory/{game_id}`    | Victory message reveal             |

### API Endpoints

| Method | Endpoint                        | Description                              |
|--------|---------------------------------|------------------------------------------|
| POST   | `/api/generate`                 | Generate crossword layouts from words    |
| POST   | `/api/games`                    | Create a new puzzle game                 |
| GET    | `/api/games/{game_id}`          | Fetch public game info (no answers)      |
| POST   | `/api/games/{game_id}/verify`   | Verify password and unlock word list     |
| POST   | `/api/games/{game_id}/complete` | Mark as solved, return victory message   |
| GET    | `/api/cache/stats`              | View cache hit/miss statistics           |

### Running Tests

```bash
# Start the server first, then in another terminal:
python test_api.py
python test_games.py
python test_cache_ratelimit.py
python test_fullflow.py
```

## How It Works

1. **Creator** visits `/`, enters words with hints, generates layouts, picks one, sets a title, password, and secret victory message.
2. The app returns a shareable link (`/play/{game_id}`) and the password.
3. **Recipient** opens the link, enters the password to unlock the puzzle.
4. They solve the interactive crossword — correct words lock with a hearts pattern and chime.
5. When all words are solved, they're redirected to `/victory/{game_id}` where the secret message is revealed.
