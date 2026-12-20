"""Add clearly labelled demo reader requests to the existing database."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


_PROMPT_TEMPLATES = (
    "Порадьте книгу з настроєм «{mood}», будь ласка.",
    "Шукаю історію в жанрі {genre}, де є {keyword}.",
    "Хочу почитати щось про {keyword} з атмосферою «{mood}».",
    "Підберіть, будь ласка, книгу: {genre}, настрій — {mood}.",
    "Є щось цікаве про {keyword}? Бажано в настрої «{mood}».",
)

_NO_RESULT_REQUESTS = (
    ("Шукаю історію про загублений маяк і родинну таємницю.", "Пригоди", "маяк"),
    ("Порадьте роман про мандрівку крізь сни на Марсі.", "Наукова фантастика", "сни на Марсі"),
    ("Хочу прочитати детектив про викрадений годинник у підводному місті.", "Детектив", "підводне місто"),
    ("Підберіть історію про ліс, що змінює пори року за бажанням героя.", "Фентезі", "живий ліс"),
    ("Шукаю роман про листи з майбутнього та стару обсерваторію.", "Роман", "обсерваторія"),
)


def _load_project_env() -> None:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def main() -> None:
    _load_project_env()
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Set DATABASE_URL in the environment or project .env file.")

    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    try:
        with engine.begin() as connection:
            candidates = list(connection.execute(text("""
                SELECT m.id AS mood_id, m.name AS mood,
                       b.id AS book_id,
                       COALESCE(g.name, 'Книги з каталогу') AS genre,
                       COALESCE(k.name, m.name) AS keyword
                FROM moods AS m
                JOIN book_moods AS bm ON bm.mood_id = m.id
                JOIN books AS b ON b.id = bm.book_id
                LEFT JOIN LATERAL (
                    SELECT genre.name
                    FROM book_genres AS bg JOIN genres AS genre ON genre.id = bg.genre_id
                    WHERE bg.book_id = b.id ORDER BY genre.name LIMIT 1
                ) AS g ON TRUE
                LEFT JOIN LATERAL (
                    SELECT keyword.name
                    FROM book_keywords AS bk JOIN keywords AS keyword ON keyword.id = bk.keyword_id
                    WHERE bk.book_id = b.id ORDER BY keyword.name LIMIT 1
                ) AS k ON TRUE
                WHERE g.name IS NOT NULL AND k.name IS NOT NULL
                ORDER BY m.name, b.title, b.id
                LIMIT 100
            """)).mappings())
            if not candidates:
                raise RuntimeError("No mood-linked books are available for realistic demo requests.")

            inserted = 0
            for index in range(1, 36):
                reader_id = str(uuid5(NAMESPACE_URL, f"the-secret-library-demo-reader-v1-{index:02d}"))
                username = f"demo_reader_{index:02d}"
                user_id = connection.execute(text("""
                    INSERT INTO users (web_reader_id, username)
                    VALUES (CAST(:reader_id AS UUID), :username)
                    ON CONFLICT (web_reader_id) DO UPDATE SET username = EXCLUDED.username
                    RETURNING id
                """), {"reader_id": reader_id, "username": username}).scalar_one()
                has_request = connection.execute(text(
                    "SELECT EXISTS (SELECT 1 FROM mood_searches WHERE user_id = :user_id)"
                ), {"user_id": user_id}).scalar_one()
                if has_request:
                    continue

                if index <= 15 or index >= 21:
                    book = candidates[(index - 1) % len(candidates)]
                    values = {
                        "user_id": user_id,
                        "mood_text": _PROMPT_TEMPLATES[(index - 1) % len(_PROMPT_TEMPLATES)].format(**book),
                        "mood_id": book["mood_id"],
                        "genre": book["genre"],
                        "keyword": book["keyword"],
                        "book_id": book["book_id"],
                    }
                else:
                    prompt, genre, keyword = _NO_RESULT_REQUESTS[index - 16]
                    values = {
                        "user_id": user_id,
                        "mood_text": prompt,
                        "mood_id": None,
                        "genre": genre,
                        "keyword": keyword,
                        "book_id": None,
                    }

                search_id = connection.execute(text("""
                    INSERT INTO mood_searches
                        (user_id, mood_text, matched_mood_id, genre_text, keyword_text, created_at)
                    VALUES (:user_id, :mood_text, :mood_id, :genre, :keyword,
                            CURRENT_TIMESTAMP - (:day_offset * INTERVAL '1 day'))
                    RETURNING id
                """), {**values, "day_offset": (20 - index) % 14}).scalar_one()
                if values["book_id"] is not None:
                    connection.execute(text("""
                        INSERT INTO recommendations (mood_search_id, book_id, position)
                        VALUES (:search_id, :book_id, 1)
                    """), {"search_id": search_id, "book_id": values["book_id"]})
                inserted += 1
    finally:
        engine.dispose()

    print(f"Added {inserted} demo requests; the 15 additional entries each have a matching catalog recommendation.")


if __name__ == "__main__":
    main()
