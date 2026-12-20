"""HTTP API endpoints for the book recommendation bot."""

import asyncio
import base64
import binascii
import hashlib
import hmac
import ipaddress
import logging
import math
import os
import secrets
import threading
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAIError, RateLimitError
from pydantic import BaseModel, Field, UUID4, field_validator
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse

from app.database import expire_pending_actions, initialize_search_schema, save_web_book_search
from app.ai_chat import (
    ChatConfigurationError,
    ChatToolExecutionError,
    PendingActionError,
    cancel_pending_action,
    chat_with_library,
    confirm_pending_action,
)
from app.ai_analysis import (
    OpenAIConfigurationError,
    ReadingTrendAnalysisResponse,
    analyze_reading_trends,
)

logging.basicConfig(level=logging.INFO)

ADMIN_PASSWORD = "0000"
ADMIN_SESSION_COOKIE = "secret_library_admin"
ADMIN_SESSION_SECONDS = 12 * 60 * 60
ADMIN_SESSION_SECRET = hashlib.sha256(
    os.getenv("ADMIN_SESSION_SECRET", "").encode("utf-8")
).digest() if os.getenv("ADMIN_SESSION_SECRET") else secrets.token_bytes(32)
AUTH_EXEMPT_PATHS = {
    "/api/auth/login",
    "/api/auth/session",
    "/api/auth/logout",
}
READER_ACCESS_PATHS = {
    "/api/users-mood",
    "/api/result",
    "/api/books/search",
    "/api/book-quotes",
}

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
                detail="Too many AI Librarian messages. Wait a minute and try again.",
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
                detail="A message in this conversation is already being processed. Wait for the response.",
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
        raise RuntimeError("Set DATABASE_URL in the .env file.")

    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")

    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10},
    )
    app.state.database_engine = engine
    expiration_task: asyncio.Task[None] | None = None
    try:
        initialize_search_schema(engine)
        expiration_task = asyncio.create_task(_expire_pending_actions_periodically(engine))
        yield
    finally:
        if expiration_task is not None:
            expiration_task.cancel()
            try:
                await expiration_task
            except asyncio.CancelledError:
                pass
        engine.dispose()


async def _expire_pending_actions_periodically(engine: Engine) -> None:
    while True:
        try:
            expired_count = await asyncio.to_thread(expire_pending_actions, engine)
            if expired_count:
                logging.info("Expired %s pending AI action(s).", expired_count)
        except SQLAlchemyError as error:
            logging.warning(
                "Could not expire pending AI actions (%s).", type(error).__name__
            )
        await asyncio.sleep(30)


app = FastAPI(lifespan=lifespan)


def _make_admin_session() -> tuple[str, int]:
    expires_at = int(time.time()) + ADMIN_SESSION_SECONDS
    nonce = secrets.token_urlsafe(24)
    payload = f"{expires_at}.{nonce}"
    signature = hmac.new(
        ADMIN_SESSION_SECRET, payload.encode("ascii"), hashlib.sha256
    ).digest()
    token = f"{payload}.{base64.urlsafe_b64encode(signature).decode('ascii').rstrip('=')}"
    return token, expires_at


def _has_valid_admin_session(request: Request) -> bool:
    token = request.cookies.get(ADMIN_SESSION_COOKIE, "")
    try:
        expires_at, nonce, signature = token.split(".", 2)
        if not expires_at.isdigit() or int(expires_at) <= int(time.time()) or not nonce:
            return False
        payload = f"{expires_at}.{nonce}"
        expected = hmac.new(
            ADMIN_SESSION_SECRET, payload.encode("ascii"), hashlib.sha256
        ).digest()
        supplied = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        return hmac.compare_digest(supplied, expected)
    except (ValueError, UnicodeError, binascii.Error):
        return False


@app.middleware("http")
async def require_admin_session(request: Request, call_next):
    if (
        request.url.path.startswith("/api/")
        and request.url.path not in AUTH_EXEMPT_PATHS
        and request.url.path not in READER_ACCESS_PATHS
        and not _has_valid_admin_session(request)
    ):
        return JSONResponse(status_code=401, content={"detail": "Authentication required."})
    return await call_next(request)


class AdminLoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


@app.post("/api/auth/login")
def admin_login(request: AdminLoginRequest, http_request: Request, response: Response) -> dict[str, bool]:
    if not hmac.compare_digest(request.password, ADMIN_PASSWORD):
        raise HTTPException(status_code=401, detail="Mistake")
    token, expires_at = _make_admin_session()
    forwarded_proto = http_request.headers.get("x-forwarded-proto", http_request.url.scheme)
    response.set_cookie(
        key=ADMIN_SESSION_COOKIE,
        value=token,
        max_age=max(0, expires_at - int(time.time())),
        httponly=True,
        secure=forwarded_proto.lower() == "https",
        samesite="strict",
        path="/",
    )
    return {"authenticated": True}


@app.get("/api/auth/session")
def admin_session_status(request: Request) -> dict[str, bool]:
    return {"authenticated": _has_valid_admin_session(request)}


@app.post("/api/auth/logout")
def admin_logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(
        key=ADMIN_SESSION_COOKIE,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return {"authenticated": False}


class AIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=255)
    reader_id: UUID4 | None = None
    language: Literal["en", "uk"] = "en"

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be empty.")
        return value


class PendingActionBook(BaseModel):
    id: int
    title: str
    author: str | None


class PendingLibraryAction(BaseModel):
    action_id: UUID4
    type: str
    title: str
    author: str | None
    cover_url: str | None
    book_description: str | None
    action_description: str
    books: list[PendingActionBook] = Field(default_factory=list)
    status: str
    expires_at: str


class AIChatResponse(BaseModel):
    message: str
    thread_id: str
    pending_actions: list[PendingLibraryAction] = Field(default_factory=list)


class PendingActionOwnerRequest(BaseModel):
    reader_id: UUID4


class MoodOption(BaseModel):
    id: int
    name: str


class BookResult(BaseModel):
    title: str
    author: str | None
    description: str | None
    cover_url: str | None


class BookQuote(BaseModel):
    text: str
    title: str
    author: str


class MoodResult(BaseModel):
    mood: str
    books: list[BookResult]


class CatalogSearchRequest(BaseModel):
    reader_id: UUID4
    mood: str | None = Field(default=None, max_length=100)
    genre: str | None = Field(default=None, max_length=100)
    keyword: str | None = Field(default=None, max_length=100)


class ReadingAnalysisRequest(BaseModel):
    language: Literal["en", "uk"] = "en"


class CatalogSearchBook(BaseModel):
    id: int
    title: str
    author: str | None = None
    description: str | None = None
    cover_url: str | None = None
    moods: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class CatalogSearchResponse(BaseModel):
    search_id: int
    books: list[CatalogSearchBook]
    count: int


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
            reader_id=str(request.reader_id) if request.reader_id else None,
            language=request.language,
        )
        return AIChatResponse(**response)
    except ChatConfigurationError as error:
        raise HTTPException(
            status_code=503,
            detail="AI chat is unavailable because OPENAI_API_KEY is not configured.",
        ) from error
    except ChatToolExecutionError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not read the book catalog.",
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not read the book catalog.",
        ) from error
    except APITimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="The AI assistant timed out.",
        ) from error
    except (APIConnectionError, InternalServerError) as error:
        raise HTTPException(
            status_code=503,
            detail="The AI assistant is temporarily unavailable.",
        ) from error
    except RateLimitError as error:
        raise HTTPException(
            status_code=503,
            detail="The AI service cannot process the request right now. Check OpenAI API usage limits or billing settings.",
        ) from error
    except OpenAIError as error:
        raise HTTPException(
            status_code=502,
            detail="Could not get a response from the AI assistant.",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=502,
            detail="The AI assistant returned an invalid response.",
        ) from error
    finally:
        _release_ai_chat_thread(thread_lock_key)


@app.post("/api/ai/actions/{action_id}/confirm")
def confirm_ai_library_action(
    action_id: UUID4,
    request: PendingActionOwnerRequest,
    http_request: Request,
) -> dict[str, object]:
    """Execute a stored pending action only after explicit user confirmation."""
    _enforce_ai_chat_rate_limit(http_request)
    try:
        engine: Engine = app.state.database_engine
        return confirm_pending_action(engine, str(action_id), str(request.reader_id))
    except PendingActionError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not add the book to the personal library.",
        ) from error


@app.post("/api/ai/actions/{action_id}/cancel")
def cancel_ai_library_action(
    action_id: UUID4,
    request: PendingActionOwnerRequest,
    http_request: Request,
) -> dict[str, object]:
    """Cancel a stored pending action without accepting frontend parameters."""
    _enforce_ai_chat_rate_limit(http_request)
    try:
        engine: Engine = app.state.database_engine
        return cancel_pending_action(engine, str(action_id), str(request.reader_id))
    except PendingActionError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not cancel the action.",
        ) from error


@app.post("/api/ai/analyze-reading-trends", response_model=ReadingTrendAnalysisResponse)
def post_analyze_reading_trends(request: ReadingAnalysisRequest) -> ReadingTrendAnalysisResponse:
    """Analyze database-derived reading patterns with the configured OpenAI model."""
    engine: Engine = app.state.database_engine
    configured_key = os.getenv("OPENAI_API_KEY", "").strip()
    api_key = configured_key if configured_key and not configured_key.lower().startswith("your_") else None
    model = os.getenv("OPENAI_MODEL", "gpt-6-luna").strip() or "gpt-6-luna"
    try:
        return analyze_reading_trends(engine, api_key, model, language=request.language)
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
            detail="Could not retrieve moods from the database.",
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
            raise HTTPException(status_code=404, detail="Mood not found.")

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
            detail="Could not retrieve recommendations from the database.",
        ) from error


@app.get("/api/book-quotes", response_model=list[BookQuote])
def get_book_quotes() -> list[BookQuote]:
    """Return short public-domain quotations only when their books exist in the catalog."""
    quotes = [
        ("Pride and Prejudice", "Jane Austen", "It is a truth universally acknowledged..."),
        ("Pride and Prejudice", "Jane Austen", "I could easily forgive his pride, if he had not mortified mine."),
        ("Pride and Prejudice", "Jane Austen", "I declare, after all, there is no enjoyment like reading!"),
        ("Pride and Prejudice", "Jane Austen", "You must allow me to tell you how ardently I admire and love you."),
        ("Jane Eyre", "Charlotte Brontë", "I am no bird; and no net ensnares me..."),
        ("Jane Eyre", "Charlotte Brontë", "Reader, I married him."),
        ("Wuthering Heights", "Emily Brontë", "Whatever our souls are made of, his and mine are the same..."),
        ("Wuthering Heights", "Emily Brontë", "I wish I were a girl again, half savage and hardy, and free..."),
        ("The Secret Garden", "Frances Hodgson Burnett", "Where you tend a rose, my lad,\nA thistle cannot grow."),
        ("The Secret Garden", "Frances Hodgson Burnett", "There is Magic in there—good Magic, you know, Mary."),
    ]
    conditions = []
    parameters: dict[str, str] = {}
    for index, (title, author, _) in enumerate(quotes):
        conditions.append(f"(LOWER(title) = :title_{index} AND LOWER(author) = :author_{index})")
        parameters[f"title_{index}"] = title.lower()
        parameters[f"author_{index}"] = author.lower()

    try:
        engine: Engine = app.state.database_engine
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT title, author FROM books WHERE " + " OR ".join(conditions)),
                parameters,
            ).mappings()
            catalog_books = {(row["title"].casefold(), row["author"].casefold()) for row in rows}
        return [
            BookQuote(text=quote, title=title, author=author)
            for title, author, quote in quotes
            if (title.casefold(), author.casefold()) in catalog_books
        ]
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="Could not open the quote collection.") from error


@app.post("/api/books/search", response_model=CatalogSearchResponse)
def search_catalog(request: CatalogSearchRequest) -> CatalogSearchResponse:
    """Search the live catalog by mood, genre and keyword."""
    filters = {
        "mood": request.mood,
        "genre": request.genre,
        "keyword": request.keyword,
    }
    if not any(value and value.strip() for value in filters.values()):
        raise HTTPException(status_code=422, detail="Enter a mood, genre, or keyword.")

    try:
        engine: Engine = app.state.database_engine
        result = save_web_book_search(
            engine,
            str(request.reader_id),
            request.mood,
            request.genre,
            request.keyword,
        )
        return CatalogSearchResponse(**result)
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=503,
            detail="Could not search the book catalog.",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Check the search parameters.") from error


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
            detail="Could not retrieve the request history from the database.",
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
            detail="Could not retrieve dashboard statistics from the database.",
        ) from error
