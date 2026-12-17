"""Collect factual reading trends and request a structured LLM analysis."""

from __future__ import annotations

from datetime import datetime, timezone

from openai import OpenAI
from pydantic import BaseModel
from sqlalchemy import Engine, text

from app.prompts.reading_insights_prompt import build_reading_insights_prompt
from app.prompts.token_count import count_prompt_tokens

DISTRIBUTION_LIMIT = 100
TOP_RECOMMENDED_BOOK_LIMIT = 20


class ReadingTrendMetrics(BaseModel):
    request_count: int
    book_count: int
    unique_mood_count: int
    unique_genre_count: int
    unique_keyword_count: int
    recommended_request_count: int
    no_result_request_count: int
    requests_without_matched_mood_count: int
    requests_with_unmatched_genre_count: int
    requests_with_unmatched_keyword_count: int
    books_without_mood_tags_count: int
    books_without_genre_tags_count: int
    books_without_keyword_tags_count: int


class ReadingTrendCoverage(BaseModel):
    raw_user_records_sent_to_model: bool
    aggregate_groups_sent_to_model: int
    distribution_limit_per_group: int
    ratings_available: bool
    estimated_prompt_tokens: int | None = None
    tokenizer_encoding: str | None = None
    tokenizer_matches_model: bool | None = None


class ReadingTrendNarrative(BaseModel):
    summary: str
    popular_moods: list[str]
    popular_genres: list[str]
    top_keywords: list[str]
    reader_insights: list[str]
    recommendation_issues: list[str]
    advice: list[str]
    facts: list[str]
    hypotheses: list[str]
    caveats: list[str]


class ReadingTrendAnalysisResponse(BaseModel):
    status: str
    model: str | None
    analyzed_at: datetime
    metrics: ReadingTrendMetrics
    coverage: ReadingTrendCoverage
    analysis: ReadingTrendNarrative | None


class OpenAIConfigurationError(RuntimeError):
    """Raised when records exist but no OpenAI credential is configured."""


class InvalidReadingTrendOutputError(ValueError):
    """Raised when the model did not return the required structured response."""


def _query_rows(connection, statement: str, limit: int = DISTRIBUTION_LIMIT) -> list[dict[str, object]]:
    return [
        dict(row)
        for row in connection.execute(
            text(statement), {"row_limit": limit}
        ).mappings()
    ]


def _collect_reading_data(
    engine: Engine,
) -> tuple[ReadingTrendMetrics, dict[str, object]]:
    with engine.connect() as connection:
        counts = connection.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*) FROM mood_searches) AS request_count,
                    (SELECT COUNT(*) FROM books) AS book_count,
                    (SELECT COUNT(*) FROM moods) AS unique_mood_count,
                    (SELECT COUNT(*) FROM genres) AS unique_genre_count,
                    (SELECT COUNT(*) FROM keywords) AS unique_keyword_count,
                    (
                        SELECT COUNT(*) FROM mood_searches AS ms
                        WHERE EXISTS (
                            SELECT 1 FROM recommendations AS r
                            WHERE r.mood_search_id = ms.id
                        )
                    ) AS recommended_request_count,
                    (
                        SELECT COUNT(*) FROM mood_searches AS ms
                        WHERE NOT EXISTS (
                            SELECT 1 FROM recommendations AS r
                            WHERE r.mood_search_id = ms.id
                        )
                    ) AS no_result_request_count,
                    (
                        SELECT COUNT(*) FROM mood_searches
                        WHERE matched_mood_id IS NULL
                    ) AS requests_without_matched_mood_count,
                    (
                        SELECT COUNT(*) FROM mood_searches AS ms
                        WHERE NULLIF(trim(ms.genre_text), '') IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM genres AS g
                              WHERE lower(trim(g.name)) = lower(trim(ms.genre_text))
                          )
                    ) AS requests_with_unmatched_genre_count,
                    (
                        SELECT COUNT(*) FROM mood_searches AS ms
                        WHERE NULLIF(trim(ms.keyword_text), '') IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1 FROM keywords AS k
                              WHERE lower(trim(k.name)) = lower(trim(ms.keyword_text))
                          )
                    ) AS requests_with_unmatched_keyword_count,
                    (
                        SELECT COUNT(*) FROM books AS b
                        WHERE NOT EXISTS (
                            SELECT 1 FROM book_moods AS bm WHERE bm.book_id = b.id
                        )
                    ) AS books_without_mood_tags_count,
                    (
                        SELECT COUNT(*) FROM books AS b
                        WHERE NOT EXISTS (
                            SELECT 1 FROM book_genres AS bg WHERE bg.book_id = b.id
                        )
                    ) AS books_without_genre_tags_count,
                    (
                        SELECT COUNT(*) FROM books AS b
                        WHERE NOT EXISTS (
                            SELECT 1 FROM book_keywords AS bk WHERE bk.book_id = b.id
                        )
                    ) AS books_without_keyword_tags_count
                """
            )
        ).mappings().one()
        metrics = ReadingTrendMetrics(**dict(counts))

        mood_distribution = _query_rows(
            connection,
            """
            SELECT m.name AS mood, COUNT(*) AS request_count
            FROM mood_searches AS ms
            JOIN moods AS m ON m.id = ms.matched_mood_id
            GROUP BY m.id, m.name
            ORDER BY request_count DESC, mood
            LIMIT :row_limit
            """,
        )
        requested_genres = _query_rows(
            connection,
            """
            SELECT g.name AS genre, COUNT(*) AS request_count
            FROM mood_searches AS ms
            JOIN genres AS g ON lower(trim(g.name)) = lower(trim(ms.genre_text))
            GROUP BY g.id, g.name
            ORDER BY request_count DESC, genre
            LIMIT :row_limit
            """,
        )
        catalog_genres = _query_rows(
            connection,
            """
            SELECT g.name AS genre, COUNT(DISTINCT bg.book_id) AS book_count
            FROM genres AS g
            JOIN book_genres AS bg ON bg.genre_id = g.id
            GROUP BY g.id, g.name
            ORDER BY book_count DESC, g.name
            LIMIT :row_limit
            """,
        )
        requested_keywords = _query_rows(
            connection,
            """
            SELECT k.name AS keyword, COUNT(*) AS request_count
            FROM mood_searches AS ms
            JOIN keywords AS k ON lower(trim(k.name)) = lower(trim(ms.keyword_text))
            GROUP BY k.id, k.name
            ORDER BY request_count DESC, keyword
            LIMIT :row_limit
            """,
        )
        catalog_keywords = _query_rows(
            connection,
            """
            SELECT k.name AS keyword, COUNT(DISTINCT bk.book_id) AS book_count
            FROM keywords AS k
            JOIN book_keywords AS bk ON bk.keyword_id = k.id
            GROUP BY k.id, k.name
            ORDER BY book_count DESC, k.name
            LIMIT :row_limit
            """,
        )
        most_recommended_books = _query_rows(
            connection,
            """
            SELECT b.title, b.author,
                   COUNT(DISTINCT r.mood_search_id) AS recommendation_count
            FROM recommendations AS r
            JOIN books AS b ON b.id = r.book_id
            GROUP BY b.id, b.title, b.author
            ORDER BY recommendation_count DESC, b.title
            LIMIT :row_limit
            """,
            TOP_RECOMMENDED_BOOK_LIMIT,
        )
        no_result_moods = _query_rows(
            connection,
            """
            SELECT m.name AS mood, COUNT(*) AS request_count
            FROM mood_searches AS ms
            JOIN moods AS m ON m.id = ms.matched_mood_id
            WHERE NOT EXISTS (
                SELECT 1 FROM recommendations AS r WHERE r.mood_search_id = ms.id
            )
            GROUP BY m.id, m.name
            ORDER BY request_count DESC, mood
            LIMIT :row_limit
            """,
        )
        no_result_genres = _query_rows(
            connection,
            """
            SELECT g.name AS genre, COUNT(*) AS request_count
            FROM mood_searches AS ms
            JOIN genres AS g ON lower(trim(g.name)) = lower(trim(ms.genre_text))
            WHERE NOT EXISTS (
                SELECT 1 FROM recommendations AS r WHERE r.mood_search_id = ms.id
            )
            GROUP BY g.id, g.name
            ORDER BY request_count DESC, genre
            LIMIT :row_limit
            """,
        )
        no_result_keywords = _query_rows(
            connection,
            """
            SELECT k.name AS keyword, COUNT(*) AS request_count
            FROM mood_searches AS ms
            JOIN keywords AS k ON lower(trim(k.name)) = lower(trim(ms.keyword_text))
            WHERE NOT EXISTS (
                SELECT 1 FROM recommendations AS r WHERE r.mood_search_id = ms.id
            )
            GROUP BY k.id, k.name
            ORDER BY request_count DESC, keyword
            LIMIT :row_limit
            """,
        )
    dataset: dict[str, object] = {
        "metrics": metrics.model_dump(),
        "mood_distribution_by_request": mood_distribution,
        "requested_genres": requested_genres,
        "catalog_genres_by_book_count": catalog_genres,
        "requested_keywords": requested_keywords,
        "catalog_keywords_by_book_count": catalog_keywords,
        "most_recommended_books": most_recommended_books,
        "no_result_moods": no_result_moods,
        "no_result_genres": no_result_genres,
        "no_result_keywords": no_result_keywords,
    }
    return metrics, dataset


def analyze_reading_trends(
    engine: Engine,
    api_key: str | None,
    model: str = "gpt-6-luna",
    language: str = "en",
) -> ReadingTrendAnalysisResponse:
    metrics, dataset = _collect_reading_data(engine)
    coverage = ReadingTrendCoverage(
        raw_user_records_sent_to_model=False,
        aggregate_groups_sent_to_model=sum(
            len(rows) for key, rows in dataset.items() if key != "metrics"
        ),
        distribution_limit_per_group=DISTRIBUTION_LIMIT,
        ratings_available=False,
    )
    analyzed_at = datetime.now(timezone.utc)

    if metrics.request_count == 0:
        return ReadingTrendAnalysisResponse(
            status="insufficient_data",
            model=None,
            analyzed_at=analyzed_at,
            metrics=metrics,
            coverage=coverage,
            analysis=None,
        )
    if not api_key:
        raise OpenAIConfigurationError("OPENAI_API_KEY is not configured.")

    prompt_messages = build_reading_insights_prompt(dataset, language=language)
    token_count, tokenizer_encoding, tokenizer_matches_model = count_prompt_tokens(
        prompt_messages, model
    )
    coverage = coverage.model_copy(
        update={
            "estimated_prompt_tokens": token_count,
            "tokenizer_encoding": tokenizer_encoding,
            "tokenizer_matches_model": tokenizer_matches_model,
        }
    )
    client = OpenAI(api_key=api_key, timeout=60.0, max_retries=1)
    response = client.responses.parse(
        model=model,
        store=False,
        input=prompt_messages,
        text_format=ReadingTrendNarrative,
    )
    if response.output_parsed is None:
        raise InvalidReadingTrendOutputError("The model returned no structured output.")

    analysis = response.output_parsed
    allowed_labels = {
        "popular_moods": {
            str(row["mood"]).casefold(): str(row["mood"])
            for row in dataset["mood_distribution_by_request"]
        },
        "popular_genres": {
            str(row["genre"]).casefold(): str(row["genre"])
            for row in dataset["requested_genres"]
        },
        "top_keywords": {
            str(row["keyword"]).casefold(): str(row["keyword"])
            for row in dataset["requested_keywords"]
        },
    }
    cleaned_labels: dict[str, list[str]] = {}
    filtered_unverified_labels = False
    for field, allowed in allowed_labels.items():
        cleaned_labels[field] = []
        for value in getattr(analysis, field):
            canonical = allowed.get(value.casefold())
            if canonical is None:
                filtered_unverified_labels = True
                continue
            if canonical not in cleaned_labels[field]:
                cleaned_labels[field].append(canonical)

    if filtered_unverified_labels:
        analysis = analysis.model_copy(
            update={
                **cleaned_labels,
                "caveats": [
                    *analysis.caveats,
                    "Деякі назви категорій не показано, бо їх немає серед значень, зафіксованих у базі.",
                ],
            }
        )
    else:
        analysis = analysis.model_copy(update=cleaned_labels)

    return ReadingTrendAnalysisResponse(
        status="completed",
        model=model,
        analyzed_at=analyzed_at,
        metrics=metrics,
        coverage=coverage,
        analysis=analysis,
    )
