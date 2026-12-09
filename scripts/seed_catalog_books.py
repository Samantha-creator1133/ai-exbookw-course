"""Append 100 curated books to the PostgreSQL catalog without removing records."""

from __future__ import annotations

import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.database import initialize_search_schema


# Bibliographic title/author pairs and broad catalog tags; no descriptions or
# publication dates are supplied where they have not been independently sourced.
_CURATED_BOOKS = [
    ("The Hobbit", "J. R. R. Tolkien", "Фентезі", "Магічний", "магія"),
    ("The Fellowship of the Ring", "J. R. R. Tolkien", "Фентезі", "Пригодницький", "подорож"),
    ("The Two Towers", "J. R. R. Tolkien", "Фентезі", "Напружений", "магія"),
    ("The Return of the King", "J. R. R. Tolkien", "Фентезі", "Героїчний", "магія"),
    ("The Silmarillion", "J. R. R. Tolkien", "Фентезі", "Міфічний", "міфологія"),
    ("The Lion, the Witch and the Wardrobe", "C. S. Lewis", "Фентезі", "Чарівний", "магія"),
    ("Prince Caspian", "C. S. Lewis", "Фентезі", "Пригодницький", "магія"),
    ("The Voyage of the Dawn Treader", "C. S. Lewis", "Фентезі", "Пригодницький", "подорож"),
    ("The Last Battle", "C. S. Lewis", "Фентезі", "Героїчний", "магія"),
    ("A Wizard of Earthsea", "Ursula K. Le Guin", "Фентезі", "Магічний", "магія"),
    ("The Tombs of Atuan", "Ursula K. Le Guin", "Фентезі", "Загадковий", "магія"),
    ("The Farthest Shore", "Ursula K. Le Guin", "Фентезі", "Пригодницький", "подорож"),
    ("The Name of the Wind", "Patrick Rothfuss", "Фентезі", "Магічний", "магія"),
    ("The Wise Man's Fear", "Patrick Rothfuss", "Фентезі", "Пригодницький", "магія"),
    ("The Lies of Locke Lamora", "Scott Lynch", "Фентезі", "Напружений", "пограбування"),
    ("The Final Empire", "Brandon Sanderson", "Фентезі", "Напружений", "магія"),
    ("The Well of Ascension", "Brandon Sanderson", "Фентезі", "Героїчний", "магія"),
    ("The Hero of Ages", "Brandon Sanderson", "Фентезі", "Героїчний", "магія"),
    ("The Way of Kings", "Brandon Sanderson", "Фентезі", "Героїчний", "магія"),
    ("Words of Radiance", "Brandon Sanderson", "Фентезі", "Героїчний", "магія"),
    ("Oathbringer", "Brandon Sanderson", "Фентезі", "Героїчний", "магія"),
    ("The Rhythm of War", "Brandon Sanderson", "Фентезі", "Напружений", "магія"),
    ("Harry Potter and the Philosopher's Stone", "J. K. Rowling", "Фентезі", "Чарівний", "магія"),
    ("Harry Potter and the Chamber of Secrets", "J. K. Rowling", "Фентезі", "Загадковий", "магія"),
    ("Harry Potter and the Prisoner of Azkaban", "J. K. Rowling", "Фентезі", "Загадковий", "магія"),
    ("Harry Potter and the Goblet of Fire", "J. K. Rowling", "Фентезі", "Напружений", "магія"),
    ("Harry Potter and the Order of the Phoenix", "J. K. Rowling", "Фентезі", "Напружений", "магія"),
    ("Harry Potter and the Half-Blood Prince", "J. K. Rowling", "Фентезі", "Меланхолійний", "магія"),
    ("Harry Potter and the Deathly Hallows", "J. K. Rowling", "Фентезі", "Героїчний", "магія"),
    ("Northern Lights", "Philip Pullman", "Фентезі", "Пригодницький", "подорож"),
    ("The Subtle Knife", "Philip Pullman", "Фентезі", "Загадковий", "паралельні світи"),
    ("The Amber Spyglass", "Philip Pullman", "Фентезі", "Героїчний", "паралельні світи"),
    ("Neverwhere", "Neil Gaiman", "Фентезі", "Загадковий", "магія"),
    ("Stardust", "Neil Gaiman", "Фентезі", "Романтичний", "магія"),
    ("American Gods", "Neil Gaiman", "Фентезі", "Міфічний", "міфологія"),
    ("Good Omens", "Terry Pratchett and Neil Gaiman", "Фентезі", "Гумористичний", "апокаліпсис"),
    ("Piranesi", "Susanna Clarke", "Фентезі", "Загадковий", "лабіринт"),
    ("The Night Circus", "Erin Morgenstern", "Фентезі", "Чарівний", "магія"),
    ("The Once and Future King", "T. H. White", "Фентезі", "Міфічний", "легенда"),
    ("The Thursday Murder Club", "Richard Osman", "Детектив", "Гумористичний", "розслідування"),
    ("The Man Who Died Twice", "Richard Osman", "Детектив", "Загадковий", "розслідування"),
    ("The Bullet That Missed", "Richard Osman", "Детектив", "Загадковий", "розслідування"),
    ("The Last Devil to Die", "Richard Osman", "Детектив", "Напружений", "розслідування"),
    ("The Murder of Roger Ackroyd", "Agatha Christie", "Детектив", "Загадковий", "розслідування"),
    ("Murder on the Orient Express", "Agatha Christie", "Детектив", "Загадковий", "розслідування"),
    ("And Then There Were None", "Agatha Christie", "Детектив", "Напружений", "таємниця"),
    ("The ABC Murders", "Agatha Christie", "Детектив", "Напружений", "розслідування"),
    ("The Hound of the Baskervilles", "Arthur Conan Doyle", "Детектив", "Моторошний", "розслідування"),
    ("The Sign of the Four", "Arthur Conan Doyle", "Детектив", "Загадковий", "розслідування"),
    ("The Maltese Falcon", "Dashiell Hammett", "Детектив", "Напружений", "розслідування"),
    ("The Big Sleep", "Raymond Chandler", "Детектив", "Похмурий", "розслідування"),
    ("The Moonstone", "Wilkie Collins", "Детектив", "Загадковий", "таємниця"),
    ("The Woman in White", "Wilkie Collins", "Детектив", "Моторошний", "таємниця"),
    ("The Girl with the Dragon Tattoo", "Stieg Larsson", "Детектив", "Напружений", "розслідування"),
    ("The Girl Who Played with Fire", "Stieg Larsson", "Детектив", "Напружений", "розслідування"),
    ("The Girl Who Kicked the Hornets' Nest", "Stieg Larsson", "Детектив", "Напружений", "розслідування"),
    ("Gone Girl", "Gillian Flynn", "Детектив", "Напружений", "таємниця"),
    ("The Girl on the Train", "Paula Hawkins", "Детектив", "Напружений", "таємниця"),
    ("The Silent Patient", "Alex Michaelides", "Детектив", "Напружений", "психологія"),
    ("Big Little Lies", "Liane Moriarty", "Детектив", "Загадковий", "таємниця"),
    ("In the Woods", "Tana French", "Детектив", "Похмурий", "розслідування"),
    ("The Devotion of Suspect X", "Keigo Higashino", "Детектив", "Загадковий", "розслідування"),
    ("The Tokyo Zodiac Murders", "Soji Shimada", "Детектив", "Загадковий", "таємниця"),
    ("The Snowman", "Jo Nesbø", "Детектив", "Моторошний", "розслідування"),
    ("Shutter Island", "Dennis Lehane", "Детектив", "Психологічний", "таємниця"),
    ("Magpie Murders", "Anthony Horowitz", "Детектив", "Загадковий", "розслідування"),
    ("The Cuckoo's Calling", "Robert Galbraith", "Детектив", "Загадковий", "розслідування"),
    ("The Reversal", "Michael Connelly", "Детектив", "Напружений", "суд"),
    ("The Dry", "Jane Harper", "Детектив", "Похмурий", "розслідування"),
    ("Dune", "Frank Herbert", "Наукова фантастика", "Епічний", "космос"),
    ("Dune Messiah", "Frank Herbert", "Наукова фантастика", "Похмурий", "космос"),
    ("Children of Dune", "Frank Herbert", "Наукова фантастика", "Епічний", "космос"),
    ("Foundation", "Isaac Asimov", "Наукова фантастика", "Інтелектуальний", "майбутнє"),
    ("Foundation and Empire", "Isaac Asimov", "Наукова фантастика", "Епічний", "майбутнє"),
    ("Second Foundation", "Isaac Asimov", "Наукова фантастика", "Загадковий", "майбутнє"),
    ("I, Robot", "Isaac Asimov", "Наукова фантастика", "Інтелектуальний", "роботи"),
    ("Ender's Game", "Orson Scott Card", "Наукова фантастика", "Напружений", "космос"),
    ("Speaker for the Dead", "Orson Scott Card", "Наукова фантастика", "Зворушливий", "контакт"),
    ("Neuromancer", "William Gibson", "Наукова фантастика", "Похмурий", "кіберпанк"),
    ("Snow Crash", "Neal Stephenson", "Наукова фантастика", "Пригодницький", "кіберпанк"),
    ("The Left Hand of Darkness", "Ursula K. Le Guin", "Наукова фантастика", "Зворушливий", "космос"),
    ("The Martian", "Andy Weir", "Наукова фантастика", "Пригодницький", "космос"),
    ("Project Hail Mary", "Andy Weir", "Наукова фантастика", "Пригодницький", "космос"),
    ("The Three-Body Problem", "Cixin Liu", "Наукова фантастика", "Інтелектуальний", "контакт"),
    ("The Dark Forest", "Cixin Liu", "Наукова фантастика", "Похмурий", "космос"),
    ("Death's End", "Cixin Liu", "Наукова фантастика", "Епічний", "космос"),
    ("The Handmaid's Tale", "Margaret Atwood", "Наукова фантастика", "Похмурий", "дистопія"),
    ("Fahrenheit 451", "Ray Bradbury", "Наукова фантастика", "Похмурий", "дистопія"),
    ("Nineteen Eighty-Four", "George Orwell", "Наукова фантастика", "Похмурий", "дистопія"),
    ("Brave New World", "Aldous Huxley", "Наукова фантастика", "Похмурий", "дистопія"),
    ("Do Androids Dream of Electric Sheep?", "Philip K. Dick", "Наукова фантастика", "Загадковий", "роботи"),
    ("Leviathan Wakes", "James S. A. Corey", "Наукова фантастика", "Напружений", "космос"),
    ("Hyperion", "Dan Simmons", "Наукова фантастика", "Загадковий", "космос"),
    ("Ancillary Justice", "Ann Leckie", "Наукова фантастика", "Пригодницький", "космос"),
    ("The Long Way to a Small, Angry Planet", "Becky Chambers", "Наукова фантастика", "Затишний", "подорож"),
    ("Red Mars", "Kim Stanley Robinson", "Наукова фантастика", "Інтелектуальний", "Марс"),
    ("Station Eleven", "Emily St. John Mandel", "Наукова фантастика", "Меланхолійний", "дистопія"),
    ("Kindred", "Octavia E. Butler", "Наукова фантастика", "Напружений", "подорож у часі"),
    ("Parable of the Sower", "Octavia E. Butler", "Наукова фантастика", "Похмурий", "дистопія"),
    ("Outlander", "Diana Gabaldon", "Роман", "Романтичний", "подорож у часі"),
    ("The Notebook", "Nicholas Sparks", "Роман", "Зворушливий", "кохання"),
    ("The Fault in Our Stars", "John Green", "Роман", "Меланхолійний", "кохання"),
    ("Normal People", "Sally Rooney", "Роман", "Меланхолійний", "стосунки"),
    ("The Time Traveler's Wife", "Audrey Niffenegger", "Роман", "Романтичний", "подорож у часі"),
    ("Me Before You", "Jojo Moyes", "Роман", "Зворушливий", "стосунки"),
    ("The Rosie Project", "Graeme Simsion", "Роман", "Гумористичний", "стосунки"),
    ("The Midnight Library", "Matt Haig", "Роман", "Зворушливий", "самопізнання"),
    ("A Man Called Ove", "Fredrik Backman", "Роман", "Зворушливий", "дружба"),
    ("The Book Thief", "Markus Zusak", "Роман", "Зворушливий", "війна"),
    ("The Kite Runner", "Khaled Hosseini", "Роман", "Зворушливий", "дружба"),
    ("A Thousand Splendid Suns", "Khaled Hosseini", "Роман", "Меланхолійний", "сім'я"),
    ("The Help", "Kathryn Stockett", "Роман", "Зворушливий", "дружба"),
    ("Where the Crawdads Sing", "Delia Owens", "Роман", "Загадковий", "природа"),
    ("The Guernsey Literary and Potato Peel Pie Society", "Mary Ann Shaffer and Annie Barrows", "Роман", "Затишний", "листування"),
    ("The Seven Husbands of Evelyn Hugo", "Taylor Jenkins Reid", "Роман", "Загадковий", "кохання"),
    ("Daisy Jones & The Six", "Taylor Jenkins Reid", "Роман", "Меланхолійний", "музика"),
    ("The House in the Cerulean Sea", "TJ Klune", "Роман", "Затишний", "родина"),
    ("Eleanor Oliphant Is Completely Fine", "Gail Honeyman", "Роман", "Зворушливий", "самопізнання"),
    ("The Storied Life of A. J. Fikry", "Gabrielle Zevin", "Роман", "Затишний", "книги"),
    ("The Unlikely Pilgrimage of Harold Fry", "Rachel Joyce", "Роман", "Зворушливий", "подорож"),
    ("The Joy Luck Club", "Amy Tan", "Роман", "Зворушливий", "родина"),
    ("The Lovely Bones", "Alice Sebold", "Роман", "Меланхолійний", "родина"),
    ("The Secret Life of Bees", "Sue Monk Kidd", "Роман", "Зворушливий", "самопізнання"),
    ("The Goldfinch", "Donna Tartt", "Роман", "Меланхолійний", "самопізнання"),
]

BOOKS = [
    book
    for genre in ("Фентезі", "Детектив", "Наукова фантастика", "Роман")
    for book in [row for row in _CURATED_BOOKS if row[2] == genre][:25]
]


def main() -> None:
    if len(BOOKS) != 100:
        raise RuntimeError(f"Expected 100 curated books, found {len(BOOKS)}")

    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")
    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")

    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    added = 0
    try:
        initialize_search_schema(engine)
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": 741_051_904})
            for title, author, genre_name, mood_name, keyword_name in BOOKS:
                existing = connection.execute(
                    text("""
                        SELECT id FROM books
                        WHERE lower(trim(title)) = lower(trim(:title))
                          AND lower(trim(COALESCE(author, ''))) = lower(trim(:author))
                        LIMIT 1
                    """),
                    {"title": title, "author": author},
                ).scalar_one_or_none()
                if existing is not None:
                    continue

                book_id = connection.execute(
                    text("""
                        INSERT INTO books (title, author)
                        VALUES (:title, :author)
                        RETURNING id
                    """),
                    {"title": title, "author": author},
                ).scalar_one()

                genre_id = connection.execute(
                    text("INSERT INTO genres (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"),
                    {"name": genre_name},
                ).scalar_one()
                mood_id = connection.execute(
                    text("INSERT INTO moods (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"),
                    {"name": mood_name},
                ).scalar_one()
                keyword_id = connection.execute(
                    text("INSERT INTO keywords (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"),
                    {"name": keyword_name},
                ).scalar_one()
                connection.execute(text("INSERT INTO book_genres (book_id, genre_id) VALUES (:book_id, :facet_id) ON CONFLICT DO NOTHING"), {"book_id": book_id, "facet_id": genre_id})
                connection.execute(text("INSERT INTO book_moods (book_id, mood_id) VALUES (:book_id, :facet_id) ON CONFLICT DO NOTHING"), {"book_id": book_id, "facet_id": mood_id})
                connection.execute(text("INSERT INTO book_keywords (book_id, keyword_id) VALUES (:book_id, :facet_id) ON CONFLICT DO NOTHING"), {"book_id": book_id, "facet_id": keyword_id})
                added += 1

            if added not in {0, 100}:
                raise RuntimeError(f"Expected to append 100 new books, found {added}; transaction rolled back")
        if added:
            print(f"Added {added} books; existing books were preserved.")
        else:
            print("All curated books are already present; no rows were changed.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
