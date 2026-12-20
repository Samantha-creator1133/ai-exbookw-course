# Інструкції для агентів у The Secret Library

Цей файл є робочим контекстом репозиторію. Перед змінами прочитайте відповідний код і цей файл. Описуйте фактичну поведінку за кодом; не вигадуйте маршрути, поля, таблиці чи гарантії.

## Продукт і користувачі

The Secret Library — книжковий сервіс для читачів, яким потрібні рекомендації за настроєм, жанром і ключовими словами. Основна функція — знайти книги в каталозі, показати релевантні результати й зберегти пошукові запити для історії та аналітики.

Цільова аудиторія:

- читачі, які шукають книгу за настроєм, жанром або темами сюжету;
- адміністратор, який переглядає каталог, запити читачів і статистику;
- користувачі Telegram-бота, які підбирають книги за настроєм.

Не називайте AI необхідним для звичайного пошуку: каталог і звичайні рекомендації працюють через backend та Neon DB. AI Insights і AI chat залежать від OpenAI API.

## Архітектура

### Frontend

- React 19, Vite; код інтерфейсу — `frontend/src/App.jsx` і `frontend/src/style.css`.
- У локальному Docker Compose Nginx з `frontend/nginx.conf` віддає React build на `http://localhost:3000` і проксуює `/api/` до API service.
- У Render production React збирається у `Dockerfile.render`; зібрані файли копіюються в Python image як `frontend_dist`. FastAPI віддає frontend і API з одного origin.
- Frontend звертається до backend відносними шляхами `/api/...`. Він не підключається до Neon і не повинен отримувати API keys, DB URLs або інші секрети.

### Backend та бот

- `app/api.py` — FastAPI, валідація HTTP-запитів, admin session middleware, SQLAlchemy-запити, OpenAI orchestration та static frontend mount.
- `app/database.py` — операції каталогу, пошуку, рекомендацій і записів бази.
- `app/ai_analysis.py`, `app/ai_chat.py`, `app/prompts/` — AI-аналітика, chat orchestration, prompt і підрахунок prompt tokens.
- `app/main.py` — Telegram bot на aiogram; запускається окремо від API.
- `app/render_api.py` — production entry point API: слухає `PORT` на `0.0.0.0`.

### Дані та зовнішні сервіси

- `db/schema.sql` задає початкову схему. `initialize_search_schema` в `app/database.py` застосовує додаткові idempotent зміни при старті API. Перед зміною схеми перевіряйте обидва місця; не створюйте дублікати таблиць.
- Neon Postgres — постійне сховище. Не покладайте важливі дані на локальний диск Render.
- OpenAI API викликається тільки backend-кодом і лише для AI-функцій/необов'язкових AI-описів. Відсутність ключа або помилки/ліміти API не повинні ламати каталог, пошук та звичайні рекомендації.
- Без ключа AI endpoints повертають контрольовану помилку недоступності; не підмінюйте її вигаданими AI-відповідями й не позначайте mock як реальний AI.

## Запуск

З кореня репозиторію створіть локальний env-файл та запустіть Docker Compose:

```bash
cp .env.example .env
docker compose up --build
```

Заповніть потрібні локальні значення в `.env` до запуску. Frontend доступний на `http://localhost:3000`; Compose запускає frontend, API та Telegram bot. Для фону: `docker compose up --build -d`; зупинка: `docker compose down`.

Перед першим підключенням до порожньої Neon DB виконайте `db/schema.sql`. Compose API слухає внутрішній порт `8000`; frontend Nginx робить proxy. `API_PROXY_TARGET` використовується тільки Vite dev server.

## Render deployment

- `render.yaml` — Blueprint. Web Service використовує кореневий Docker context, `Dockerfile.render`, команду `python -m app.render_api` і health check `/ready`.
- `Dockerfile.render` — production multi-stage image: Node збирає Vite frontend; Python image встановлює `requirements.txt`, копіює backend і frontend build.
- Blueprint також описує окремий Telegram background worker із `python -m app.main`. Render Free не має безкоштовного background worker plan; попередьте користувача перед діями, які можуть створити платний сервіс.
- Render видає технічний `onrender.com` URL після deployment. Custom domain і DNS мають описуватися за реальною перевіркою, не припускайте значень.
- `/health` перевіряє, що процес відповідає; `/ready` додатково перевіряє DB connection. Не повертайте connection string, exception text або секрети з жодного health endpoint.

## API-контракти

Контракти реалізовані в `app/api.py`. Frontend викликає backend за same-origin `/api/...`. Не змінюйте формат без узгодження з відповідними типами та викликами у `frontend/src/App.jsx`.

### Стан сервісу та сесія адміністратора

| Method і path | Доступ | Контракт / призначення |
| --- | --- | --- |
| `GET /health` | Публічний | Liveness. HTTP 200 і `{ "status": "ok", "service": "The Secret Library" }`; не перевіряє DB. |
| `GET /ready` | Публічний | Readiness. Виконує `SELECT 1`; HTTP 503 із безпечним повідомленням при недоступній DB. |
| `POST /api/auth/login` | Публічний | Body `{ "password": string }`; при успіху ставить підписану HttpOnly cookie та повертає `{ "authenticated": true }`, інакше 401. |
| `GET /api/auth/session` | Публічний | Повертає `{ "authenticated": boolean }` за cookie. |
| `POST /api/auth/logout` | Публічний | Видаляє session cookie; повертає `{ "authenticated": false }`. |

Admin middleware захищає інші `/api/*` маршрути, крім reader routes нижче та `GET /api/books/{book_id}/description`. Не обходьте backend auth на frontend.

### Каталог і звичайний пошук

| Method і path | Доступ | Контракт / призначення |
| --- | --- | --- |
| `GET /api/users-mood` | Reader | Масив `{ id, name }` доступних настроїв. |
| `GET /api/result?mood_id=<positive int>` | Reader | `{ mood, books }`; до п'яти книг за настроєм або fallback настроєм, якщо прямого збігу немає. |
| `POST /api/books/search` | Reader | Body: `reader_id` UUID, необов'язкові `mood`, `genre`, `keyword` (до 100 символів); потрібен хоча б один фільтр. Зберігає запит і повертає `{ search_id, books, count, match_type }`, де тип — `exact`, `similar` або `none`. |
| `GET /api/books/{book_id}/description?language=en|uk` | Reader | `{ description: string|null }`; отримує короткий опис, коли джерело доступне. |
| `GET /api/book-quotes` | Reader | Масив `{ text, title, author }` для цитат книг, які є в каталозі. |

### Admin журнал та аналітика

| Method і path | Доступ | Контракт / призначення |
| --- | --- | --- |
| `GET /api/mood-searches?limit=1..500` | Admin | Останні пошукові записи з mood/request, жанром, keyword, часом і рекомендованими книгами; limit за замовчуванням 100. |
| `GET /api/summary` | Admin | Реальні DB counters: запити, книги, настрої, keywords, запити з рекомендаціями та без результатів. |
| `POST /api/ai/analyze-reading-trends` | Admin, OpenAI required | Body `{ "language": "en"|"uk" }`; повертає status, metrics, coverage і структурований analysis або `insufficient_data`. Не передавати raw user records/PII у prompt. |

Сумісні приховані aliases: `GET /api/admin/mood-searches` та `GET /api/admin/stats`; не використовуйте їх замість основних контрактів без причини.

### AI chat і контрольовані дії

| Method і path | Доступ | Контракт / призначення |
| --- | --- | --- |
| `POST /api/ai/chat` | Admin, OpenAI required | Body: `{ message, thread_id?, reader_id?, language? }`; message 1–4000 символів, language `en` або `uk`. Відповідь: `{ message, thread_id, pending_actions[] }`. Наступне повідомлення передає попередній `thread_id`. Є per-process rate limit 12 запитів/хв на IP і блокування паралельного запиту в тому самому thread. |
| `POST /api/ai/actions/{action_id}/confirm` | Admin | Body `{ reader_id }`. Backend завантажує parameters зі збереженої pending action, повторно перевіряє власника/expiry/status і виконує дію транзакційно. Frontend не надсилає action parameters. |
| `POST /api/ai/actions/{action_id}/cancel` | Admin | Body `{ reader_id }`; скасовує лише власну pending action і записує audit event. |

Підтвердження повторно виконаної, скасованої або простроченої дії має блокуватися. `reader_id` у поточному вебзастосунку — browser UUID, а не повноцінна акаунтна автентифікація; не описуйте його як verified identity.

## AI backend tools

`app/ai_chat.py` визначає tools для Responses API. Обмежуйте параметри й результати реальними полями каталогу; не вигадуйте схему.

### Read-only tools

- `search_books(query, mood, genre, keyword, limit)` — знаходить записи каталогу за текстом і facets; повертає лише книги з DB.
- `get_catalog_options()` — читає доступні настрої, жанри та keywords.
- `get_book_details(book_id)` — читає наявні поля книги.
- `get_recommendation_history(limit)` — повертає обмежену історію пошуку та рекомендацій без raw query text і reader identifiers.

Вони не змінюють DB. Web search у chat — окремий зовнішній read tool; не видавайте web-знайдене за запис каталогу без перевірки backend tool.

### Action preparation та write operations

- `add_book_to_library(book_id)` і `create_book_collection(name, book_ids)` — **не виконують** користувацьку зміну. Вони перевіряють книгу/добірку та готують pending action у DB зі статусом `pending`, TTL 10 хвилин.
- Реальна дія відбувається тільки у `POST .../confirm`. Після confirm додається книга в особисту бібліотеку або створюється добірка з книгами; зміни транзакційні та мають audit log.
- Cancel змінює тільки статус pending action. Для статусів, expiry, owner checks і параметрів довіряйте backend DB, не даним, повторно надісланим frontend.

Отже, tools мають read-only або action-preparation/write-after-confirm поведінку. Не називайте preparation tool прямим write-to-library tool.

## Безпека та секрети

- Локально реальні секрети зберігаються у кореневому `.env`, який виключений з Git через `.gitignore`. У production секрети задаються в Render Dashboard як environment variables; це той самий runtime secret boundary, але не файл у репозиторії.
- Ніколи не записуйте реальні ключі, паролі, токени чи connection strings у код, frontend, `AGENTS.md`, документацію, fixtures, Dockerfile, `render.yaml`, коментарі, логи або Git history.
- `.env.example` містить тільки назви змінних і безпечні placeholder values; не копіюйте з `.env` реальні значення.
- Не відкривайте, не друкуйте і не логируйте `.env` або повні конфігурації. Не включайте секрети у помилки API/stack traces. SQLAlchemy exceptions слід перетворювати на безпечні повідомлення.
- `OPENAI_API_KEY`, `DATABASE_URL`, `BOT_TOKEN`, `ADMIN_PASSWORD`, `ADMIN_SESSION_SECRET` читаються лише backend/worker. Frontend має спілкуватися з ними тільки через backend HTTP contracts.
- Перед Git commit перевіряйте `git status`, `git diff`, `git diff --check`, `.gitignore` та staged files; переконуйтеся, що `.env` і секрети не staged.
- AI може отримувати тільки потрібні дані. Не передавайте в AI usernames, email, reader IDs або повні приватні діалоги без явної технічної потреби та узгодженого контракту.
- Логування tool calls має бути privacy-safe: tool, безпечні/обмежені параметри, хеш thread ID, успішність і тип помилки; без токенів і повної історії діалогу.

## Git і перевірка перед push

- Перед змінами перевірте гілку і `git status`. Не перезаписуйте, не відкочуйте й не видаляйте незбережені користувацькі зміни.
- Робочі задачі ведіть у відповідній feature/deployment гілці. Комітні повідомлення пишіть англійською, коротко й предметно.
- Перед push перевіряйте diff, безпеку файлів та збірку, яку реально дозволяє середовище. Не заявляйте, що тест/lint/typecheck пройшов, якщо його не запускали або інструмент відсутній.
- Не зливайте зміни в `main` без окремого прямого підтвердження користувача.

### Preflight

Запускайте послідовну перевірку командою:

```bash
python scripts/preflight.py
```

Preflight зупиняється на першій помилці, показує назву етапу та причину, а після успіху всіх етапів виводить `Python OK | React OK | Docker OK | Secrets OK | Config OK | PASSED`.

Етапи перевіряють:

1. Компіляцію Python у `app`, `scripts` і `check_db.py` через `compileall`.
2. Збірку React через наявний Dockerfile фронтенду; Node/npm локально не потрібні.
3. Збірку кореневого `Dockerfile` і `Dockerfile.render`, імпорт backend у локальному образі та базову готовність API/frontend у Render-образі.
4. Пошук потенційних секретів бібліотекою `detect-secrets-hook` відносно `.secrets.baseline`. Перевіряються змінені, файли з останнього коміту та нові неігноровані файли. Значення підозрілих секретів не друкуються.
5. Наявність конфігурацій, захист `.env` у Git/Docker, Render health route і запуску, frontend build-залежностей та відсутність прямих секретних інтеграцій у frontend.

Для запуску потрібні Python, Docker із запущеним daemon і встановлений `detect-secrets-hook`. На першій збірці Docker може завантажувати базові образи та npm-залежності. Скрипт видаляє лише тимчасові Docker-образи, створені ним самим. Він не замінює повний набір pytest/lint/typecheck, якщо їх окремо не додано до етапів.

Перед push додатково перевіряйте `git status --short --branch`, `git diff --check` і diff. Якщо preflight зупинився, виправте вказану причину й запустіть його знову; недоступний інструмент або сервіс не вважайте успішною перевіркою.
