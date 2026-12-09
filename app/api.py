"""HTTP API endpoints for the book recommendation bot."""

import hashlib
import ipaddress
import logging
import math
import os
import threading
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Query, Request
from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAIError, RateLimitError
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError

from app.database import initialize_search_schema
from app.ai_chat import ChatConfigurationError, ChatToolExecutionError, chat_with_library
from app.ai_analysis import (
    OpenAIConfigurationError,
    ReadingTrendAnalysisResponse,
    analyze_reading_trends,
)

logging.basicConfig(level=logging.INFO)

AI_CHAT_RATE_LIMIT = 12
AI_CHAT_RATE_WINDOW_SECONDS = 60
AI_CHAT_RATE_CLIENT_CAPACITY = 10_000
_ai_chat_requests: OrderedDict[str, deque[float]] = OrderedDict()
_ai_chat_rate_lock = threading.Lock()
_ai_chat_active_threads: set[str] = set()
_ai_chat_thread_lock = threading.Lock()


def _client_rate_limit_key(request: Request) -> str:
    # Nginx overwrites X-Real-IP from its socket peer address before forwarding.
    forwarded_ip = request.headers.get("x-real-ip", "").strip()
    try:
        if forwarded_ip:
            return ipaddress.ip_address(forwarded_ip).compressed
    except ValueError:
        pass

    if request.client and request.client.host:
        try:
            return ipaddress.ip_address(request.client.host).compressed
        except ValueError:
            pass
    return "unknown"


def _enforce_ai_chat_rate_limit(request: Request) -> None:
    client_key = _client_rate_limit_key(request)
    now = time.monotonic()
    with _ai_chat_rate_lock:
        requests = _ai_chat_requests.get(client_key)
        if requests is None:
            if len(_ai_chat_requests) >= AI_CHAT_RATE_CLIENT_CAPACITY:
                _ai_chat_requests.popitem(last=False)
            requests = deque()
            _ai_chat_requests[client_key] = requests
        else:
            _ai_chat_requests.move_to_end(client_key)

        cutoff = now - AI_CHAT_RATE_WINDOW_SECONDS
        while requests and requests[0] <= cutoff:
            requests.popleft()

        if len(requests) >= AI_CHAT_RATE_LIMIT:
            retry_after = max(
                1,
                math.ceil(AI_CHAT_RATE_WINDOW_SECONDS - (now - requests[0])),
            )
            raise HTTPException(
                status_code=429,
                detail="Забагато повідомлень до AI Librarian. Зачекайте хвилину й спробуйте знову.",
                headers={"Retry-After": str(retry_after)},
            )

        requests.append(now)


def _claim_ai_chat_thread(request: Request, thread_id: str | None) -> str | None:
    if not thread_id:
        return None
    key_source = f"{_client_rate_limit_key(request)}:{thread_id}"
    lock_key = hashlib.sha256(key_source.encode("utf-8", errors="replace")).hexdigest()
    with _ai_chat_thread_lock:
        if lock_key in _ai_chat_active_threads:
            raise HTTPException(
                status_code=409,
                detail="У цьому діалозі вже обробляється повідомлення. Дочекайтеся відповіді.",
            )
        _ai_chat_active_threads.add(lock_key)
    return lock_key


def _release_ai_chat_thread(lock_key: str | None) -> None:
    if lock_key:
        with _ai_chat_thread_lock:
            _ai_chat_active_threads.discard(lock_key)


def _get_database_url() -> str | None:
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return database_url.strip().strip("\"'")

    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return None

    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip("\"'")

    return None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    database_url = _get_database_url()
    if not database_url:
        raise RuntimeError("Задайте DATABASE_URL у файлі .env.")

    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")

    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10},
    )
    app.state.database_engine = engine
    try:
        initialize_search_schema(engine)
        yield
    finally:
        engine.dispose()


app = FastAPI(lifespan=lifespan)


class AIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=255)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Повідомлення не може бути порожнім.")
        return value


class AIChatResponse(BaseModel):
    message: str
    thread_id: str


class MoodOption(BaseModel):
    id: int
    name: str


class BookResult(BaseModel):
    title: str
    author: str | None
    description: str | None
    cover_url: str | None


class MoodResult(BaseModel):
    mood: str
    books: list[BookResult]


class SearchRecommendation(BaseModel):
    title: str
    author: str | None


class MoodSearch(BaseModel):
    id: int
    username: str | None
    mood_text: str
    matched_mood: str | None
    genre_text: str | None
    keyword_text: str | None
    created_at: str
    recommendations: list[SearchRecommendation]


class DashboardStats(BaseModel):
    request_count: int
    book_count: int
    mood_count: int
    keyword_count: int
    recommended_request_count: int
    no_result_request_count: int


@app.post("/api/ai/chat", response_model=AIChatResponse)
def post_ai_chat(request: AIChatRequest, http_request: Request) -> AIChatResponse:
    """Chat about books using read-only backend catalog tools."""
    _enforce_ai_chat_rate_limit(http_request)
    thread_lock_key = _claim_ai_chat_thread(http_request, request.thread_id)
    try:
        engine: Engine = app.state.database_engine
        configured_key = os.getenv("OPENAI_API_KEY", "").strip()
        api_key = configured_key if configured_key and not configured_key.lower().startswith("your_") else None
        model = os.getenv("OPENAI_MODEL", "gpt-6-luna").strip() or "gpt-6-luna"
        response = chat_with_library(
            engine=engine,
            api_key=api_key,
            model=model,
            message=request.message,
            thread_id=request.thread_id,
        )
        return AIChatResponse(**response)
    except ChatConfigurationError as error:
        raise HTTPException(
            status_code=503,
            detail="AI-чат недоступний: OPENAI_API_KEY не налаштовано.",
        ) from error
    except ChatToolExecutionError as error:
        raise HTTPException(
            status_code=503,
            detail="Не вдалося прочитати дані книжкового каталогу.",
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Не вдалося прочитати дані книжкового каталогу.",
        ) from error
    except APITimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="AI-помічник не відповів вчасно.",
        ) from error
    except (APIConnectionError, InternalServerError) as error:
        raise HTTPException(
            status_code=503,
            detail="Сервіс AI-помічника тимчасово недоступний.",
        ) from error
    except RateLimitError as error:
        raise HTTPException(
            status_code=503,
            detail="AI-сервіс тимчасово не може обробити запит. Перевірте ліміти або платіжні налаштування OpenAI API.",
        ) from error
    except OpenAIError as error:
        raise HTTPException(
            status_code=502,
            detail="Не вдалося отримати відповідь від AI-помічника.",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="AI-помічник повернув некоректну відповідь.",
        ) from error
    finally:
        _release_ai_chat_thread(thread_lock_key)


@app.post("/api/ai/analyze-reading-trends", response_model=ReadingTrendAnalysisResponse)
def post_analyze_reading_trends() -> ReadingTrendAnalysisResponse:
    """Analyze database-derived reading patterns with the configured OpenAI model."""
    engine: Engine = app.state.database_engine
    configured_key = os.getenv("OPENAI_API_KEY", "").strip()
    api_key = configured_key if configured_key and not configured_key.lower().startswith("your_") else None
    model = os.getenv("OPENAI_MODEL", "gpt-6-luna").strip() or "gpt-6-luna"
    try:
        return analyze_reading_trends(engine, api_key, model)
    except OpenAIConfigurationError as error:
        raise HTTPException(
            status_code=503,
            detail="OPENAI_API_KEY is not configured; reading trends could not be analyzed.",
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not collect reading-trend data from the database.",
        ) from error
    except APITimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="The LLM analysis request timed out.",
        ) from error
    except (APIConnectionError, InternalServerError) as error:
        raise HTTPException(
            status_code=503,
            detail="The OpenAI API is temporarily unavailable.",
        ) from error
    except OpenAIError as error:
        raise HTTPException(
            status_code=502,
            detail="The LLM request could not be completed.",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="The LLM returned invalid structured JSON.",
        ) from error


@app.get("/api/users-mood", response_model=list[MoodOption])
def get_users_mood() -> list[MoodOption]:
    engine: Engine = app.state.database_engine
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT id, name FROM moods ORDER BY name")
            ).mappings()
            return [MoodOption(id=row["id"], name=row["name"]) for row in rows]
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Не вдалося отримати список настроїв із бази даних.",
        ) from error


@app.get("/api/result", response_model=MoodResult)
def get_result(mood_id: int = Query(gt=0)) -> MoodResult:
    """Return up to five books associated with the selected mood."""
    engine: Engine = app.state.database_engine
    try:
        with engine.connect() as connection:
            rows = list(
                connection.execute(
                    text(
                        """
                        SELECT m.name AS mood_name,
                               b.title,
                               b.author,
                               b.description,
                               b.cover_url
                        FROM moods AS m
                        LEFT JOIN book_moods AS bm ON bm.mood_id = m.id
                        LEFT JOIN books AS b ON b.id = bm.book_id
                        WHERE m.id = :mood_id
                        ORDER BY b.title
                        LIMIT 5
                        """
                    ),
                    {"mood_id": mood_id},
                ).mappings()
            )

        if not rows:
            raise HTTPException(status_code=404, detail="Настрій не знайдено.")

        books = [
            BookResult(
                title=row["title"],
                author=row["author"],
                description=row["description"],
                cover_url=row["cover_url"],
            )
            for row in rows
            if row["title"] is not None
        ]
        return MoodResult(mood=rows[0]["mood_name"], books=books)
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Не вдалося отримати рекомендації з бази даних.",
        ) from error


@app.get("/api/mood-searches", response_model=list[MoodSearch])
@app.get("/api/admin/mood-searches", response_model=list[MoodSearch], include_in_schema=False)
def get_mood_searches(limit: int = Query(default=100, ge=1, le=500)) -> list[MoodSearch]:
    """Return recent mood searches and the books recommended for each search."""
    engine: Engine = app.state.database_engine
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    WITH recent_searches AS (
                        SELECT id, user_id, mood_text, matched_mood_id,
                               genre_text, keyword_text, created_at
                        FROM mood_searches
                        ORDER BY created_at DESC, id DESC
                        LIMIT :row_limit
                    )
                    SELECT ms.id, u.username, ms.mood_text,
                           m.name AS matched_mood, ms.genre_text, ms.keyword_text,
                           ms.created_at,
                           b.title AS book_title, b.author AS book_author,
                           r.position
                    FROM recent_searches AS ms
                    JOIN users AS u ON u.id = ms.user_id
                    LEFT JOIN moods AS m ON m.id = ms.matched_mood_id
                    LEFT JOIN recommendations AS r ON r.mood_search_id = ms.id
                    LEFT JOIN books AS b ON b.id = r.book_id
                    ORDER BY ms.created_at DESC, ms.id DESC, r.position
                    """
                ),
                {"row_limit": limit},
            ).mappings()

        searches: dict[int, MoodSearch] = {}
        for row in rows:
            search = searches.get(row["id"])
            if search is None:
                search = MoodSearch(
                    id=row["id"],
                    username=row["username"],
                    mood_text=row["mood_text"],
                    matched_mood=row["matched_mood"],
                    genre_text=row["genre_text"],
                    keyword_text=row["keyword_text"],
                    created_at=row["created_at"].isoformat(),
                    recommendations=[],
                )
                searches[search.id] = search
            if row["book_title"] is not None:
                search.recommendations.append(
                    SearchRecommendation(
                        title=row["book_title"], author=row["book_author"]
                    )
                )
        return list(searches.values())[:limit]
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Не вдалося отримати історію запитів із бази даних.",
        ) from error


@app.get("/api/summary", response_model=DashboardStats)
@app.get("/api/admin/stats", response_model=DashboardStats, include_in_schema=False)
def get_dashboard_stats() -> DashboardStats:
    """Return live dashboard totals from the catalog and search history."""
    engine: Engine = app.state.database_engine
    try:
        with engine.connect() as connection:
            counts = connection.execute(
                text(
                    """
                    SELECT (SELECT COUNT(*) FROM mood_searches) AS request_count,
                           (SELECT COUNT(*) FROM books) AS book_count,
                           (
                               SELECT COUNT(DISTINCT lower(trim(value)))
                               FROM (
                                   SELECT name AS value FROM moods
                                   UNION ALL
                                   SELECT mood_text AS value
                                   FROM mood_searches
                                   WHERE NULLIF(trim(mood_text), '') IS NOT NULL
                               ) AS all_moods
                           ) AS mood_count,
                           (
                               SELECT COUNT(DISTINCT lower(trim(value)))
                               FROM (
                                   SELECT name AS value FROM keywords
                                   UNION ALL
                                   SELECT keyword_text AS value
                                   FROM mood_searches
                                   WHERE NULLIF(trim(keyword_text), '') IS NOT NULL
                               ) AS all_keywords
                           ) AS keyword_count,
                           (
                               SELECT COUNT(*)
                               FROM mood_searches AS ms
                               WHERE EXISTS (
                                   SELECT 1 FROM recommendations AS r
                                   WHERE r.mood_search_id = ms.id
                               )
                           ) AS recommended_request_count,
                           (
                               SELECT COUNT(*)
                               FROM mood_searches AS ms
                               WHERE NOT EXISTS (
                                   SELECT 1 FROM recommendations AS r
                                   WHERE r.mood_search_id = ms.id
                               )
                           ) AS no_result_request_count
                    """
                )
            ).mappings().one()
        return DashboardStats(
            request_count=counts["request_count"],
            book_count=counts["book_count"],
            mood_count=counts["mood_count"],
            keyword_count=counts["keyword_count"],
            recommended_request_count=counts["recommended_request_count"],
            no_result_request_count=counts["no_result_request_count"],
        )
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Не вдалося отримати статистику адмінки з бази даних.",
        ) from error
