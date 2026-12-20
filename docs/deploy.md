# Розгортання The Secret Library

Дата перевірки тарифних обмежень: 20 грудня 2026 року.

## Архітектура

Застосунок складається з React frontend, Python backend на FastAPI, Neon Postgres і необов'язкового OpenAI API.

- React показує каталог, пошук, рекомендації та адміністративні сторінки. У production frontend збирається у статичні файли та обслуговується FastAPI з того самого origin.
- FastAPI приймає запити на `/api/...`, перевіряє параметри, читає або змінює дані в Neon і виконує LLM-запити лише для AI-функцій. Frontend не підключається до Neon напряму й не отримує `OPENAI_API_KEY`.
- Neon зберігає каталог, настрої, жанри, ключові слова, пошукові запити, рекомендації та інші записи застосунку. Це постійне сховище; важливі дані не записуються у локальні файли Render.
- OpenAI API використовується для AI Reading Insights та backend AI chat. Він не потрібен для звичайного пошуку й рекомендацій за каталогом.
- Telegram-бот запускається окремим процесом `python -m app.main` і використовує `BOT_TOKEN` та `DATABASE_URL`.

```text
Browser ── same origin ──> FastAPI + built React ──> Neon Postgres
                                      └────────────> OpenAI API (optional)
Telegram ──> Bot worker ───────────────────────────> Neon Postgres
```

## Локальний запуск через Docker Compose

Потрібні Docker Desktop і локальний `.env`, створений із безпечного прикладу:

```bash
cp .env.example .env
```

Заповніть потрібні значення у `.env`. Не додавайте цей файл до Git. Для нової порожньої Neon DB спочатку виконайте `db/schema.sql`; під час запуску API також застосовує додаткову схему через `initialize_search_schema`.

Запустіть сервіси з кореня репозиторію:

```bash
docker compose up --build
```

Локальний React інтерфейс відкривається на `http://localhost:3000`. Nginx у frontend-контейнері проксуює `/api/` до backend-контейнера на порту `8000`. Compose також запускає Telegram-бота. Для зупинки натисніть `Ctrl+C`; фоновий запуск — `docker compose up --build -d`, зупинка — `docker compose down`.

## Dockerfile.render і запуск backend

`Dockerfile.render` — production Dockerfile для одного Render Web Service. Multi-stage build спершу встановлює Node.js залежності та збирає React через `npm run build`, а потім створює Python image із залежностями з `requirements.txt`, backend і `frontend_dist`. API обслуговує frontend та `/api/...` на одному origin; окремий Render Static Site для frontend не потрібен.

Команда запуску, налаштована в `render.yaml`:

```bash
python -m app.render_api
```

`app.render_api` бере порт зі змінної `PORT` (локальне значення за замовчуванням — `10000`) і прив'язується до `0.0.0.0`.

Перевірки стану:

- `GET /health` — процес backend відповідає; повертає HTTP 200 та JSON `{"status":"ok","service":"The Secret Library"}`.
- `GET /ready` — додатково виконує запит до бази. Повертає HTTP 503, якщо Neon недоступна. Саме цей endpoint заданий як Render `healthCheckPath`.

## Environment Variables

У Git зберігаються лише назви змінних і безпечні приклади у `.env.example`. Реальні значення задавайте в Render Dashboard → **Environment**. Не вставляйте секрети в `render.yaml`, Dockerfile або frontend.

| Змінна | Де використовується | Потрібна | Призначення |
| --- | --- | --- | --- |
| `DATABASE_URL` | API і Telegram worker | Так | Neon Postgres connection string; задайте окремо в сервісах через Render Dashboard/Blueprint. |
| `BOT_TOKEN` | Telegram worker | Для бота | Токен, виданий BotFather. Не потрібен для самого web/API service. |
| `ADMIN_PASSWORD` | API | Так для входу адміністратора | Пароль адміністратора. |
| `ADMIN_SESSION_SECRET` | API | Рекомендована | Підпис адміністративної сесії. Blueprint генерує випадкове значення. |
| `OPENAI_API_KEY` | API | Ні | Ключ для AI Insights, AI chat і необов'язкової генерації/перекладу опису книги. Зберігайте тільки на backend. |
| `OPENAI_MODEL` | API | Ні | Модель OpenAI; у Blueprint задано `gpt-6-luna`. |
| `PORT` | Render API | Ні локально | Render передає порт сервісу; код має безпосередньо читати це значення. |
| `API_PROXY_TARGET` | Vite dev server | Ні | Локальна ціль `/api` proxy; за замовчуванням `http://127.0.0.1:8000`. Не потрібна у production. |

`AI_MODE` у коді не використовується, тому додавати його не потрібно. Якщо OpenAI ключа немає, AI endpoints повертають зрозумілу помилку недоступності. Якщо API або quota недоступні, AI-запит може завершитися помилкою. Каталог, пошук та звичайні рекомендації продовжують працювати через backend і Neon. DEMO-відповіді від моделі не підставляються.

## Налаштування Render

У репозиторії є Blueprint `render.yaml`. Підключіть GitHub repository до Render та виберіть гілку `deploy/render`. Для Web Service перевірте:

- **Runtime:** Docker;
- **Dockerfile Path:** `Dockerfile.render` (від кореня репозиторію);
- **Docker Context:** `.`;
- **Docker Command:** `python -m app.render_api`;
- **Health Check Path:** `/ready`.

Додайте секрети `DATABASE_URL`, `ADMIN_PASSWORD` і, якщо потрібні AI-функції, `OPENAI_API_KEY` у Render Dashboard. `ADMIN_SESSION_SECRET` у Blueprint генерується автоматично. Worker для бота потребує `BOT_TOKEN`.

### Public URL

Фактичний URL можна записати лише після першого успішного deployment. Render показує його на сторінці Web Service як `onrender.com` URL. На момент створення цієї документації Render deployment не підтверджений, тому адресу не вигадано.

```text
Public URL: заповнити після першого успішного deployment у Render Dashboard
Очікуваний формат: https://<service-name>.onrender.com
```

Після deploy перевірте `https://<service-name>.onrender.com/health` і `/ready`, а потім відкрийте кореневу сторінку та перевірте один пошук книги.

## Оновлення застосунку

1. Внесіть зміни в гілку `deploy/render` і перевірте локальну Docker-збірку.
2. Закомітьте й push-ніть зміни до GitHub.
3. Render автоматично починає build/deploy пов'язаної гілки. Якщо autodeploy вимкнено, запустіть deploy вручну в Render Dashboard.
4. Перевірте build log, стан сервісу та `GET /ready`.
5. Дані каталогу та запитів залишаються в Neon; deploy не повинен зберігати їх у файловій системі контейнера.

Зміна секретів виконується через Render Dashboard → **Environment** із застосуванням/перезапуском сервісу. Не комітьте `.env`.

## Типові помилки

| Симптом | Що перевірити |
| --- | --- |
| `Dockerfile.render` відсутній у виборі Render | Render показує файли вибраної гілки. Виберіть `deploy/render`, Root Directory залиште коренем репозиторію, Dockerfile Path задайте `Dockerfile.render`. |
| Docker build не знаходить `frontend/package.json` | Перевірте Docker Context `.` і що frontend лежить у кореневій папці репозиторію. |
| API не стартує через відсутній `DATABASE_URL` | Додайте його в Environment Web Service; для окремого bot worker задайте той самий секрет у його Environment. Не вставляйте connection string у логи або документацію. |
| `/health` відповідає 200, але `/ready` — 503 | Backend працює, але Neon недоступна. Перевірте URL, пароль, роль/базу, мережевий доступ та стан Neon; не копіюйте секрет у публічні issue/logs. |
| Сервіс не проходить Render health check | Перевірте, що Docker command запускає `app.render_api`, сервіс слухає `0.0.0.0:$PORT`, а `healthCheckPath` дорівнює `/ready`. |
| Сторінка відкривається, але API повертає 404 | Перевірте, що `frontend_dist` зібраний і скопійований Dockerfile-ом; API запити мають іти на той самий origin за шляхом `/api/...`. |
| AI Insights або AI chat недоступні | Перевірте `OPENAI_API_KEY`, модель, квоту/ліміти OpenAI та серверні логи. Без AI API інші каталожні функції повинні працювати. |
| Telegram-бот не запускається | Перевірте `BOT_TOKEN`, `DATABASE_URL` і стан worker. На Render Free background worker не має безкоштовного compute plan. |

## Обмеження безкоштовних тарифів

Ліміти змінюються; перевіряйте актуальні умови перед розгортанням. Нижче наведені офіційні значення, перевірені 20 грудня 2026 року.

### Render Free

- Free Web Service засинає після 15 хвилин без вхідного HTTP/WebSocket трафіку. Перший запит після цього запускає сервіс; пробудження займає приблизно хвилину (cold start).
- На Free web service доступно до 750 безкоштовних instance hours на workspace за календарний місяць. Коли ліміт вичерпано, Free web services призупиняються до наступного місяця.
- Free instances мають обмежені CPU/RAM ресурси; Build pipeline та outbound bandwidth також мають включені місячні ліміти.
- Файлова система Render ephemeral: локальні зміни втрачаються після restart, redeploy або spin-down. Free Web Service не підтримує persistent disk. Не зберігайте локально каталог, uploads чи єдину копію важливих даних.
- Free compute доступний для Web Services, Static Sites, Render Postgres і Key Value; background worker не має Free instance. Тому повний `render.yaml` із Telegram worker може вимагати платний worker. Якщо потрібен лише безкоштовний web/API, не створюйте worker або запускайте бота окремо на дозволеному середовищі.
- Вичерпання bandwidth/build limits може призвести до призупинення сервісу або блокування нових збірок — залежно від акаунта й spend limit.

Ці обмеження стосуються Render Web Service, не Neon DB. Офіційний перелік: [Render Free instances](https://render.com/docs/free).

### Neon Free

На дату перевірки Neon Free вказує до 100 проєктів, 100 CU-hours на проєкт щомісяця, 1 GB Postgres storage і 5 GB network transfer на проєкт. Compute автоматично масштабується до нуля після 5 хвилин бездіяльності й відновлюється при наступному запиті. Після вичерпання CU-hours або network transfer compute призупиняється до наступного розрахункового періоду; при перевищенні storage операції, що збільшують базу, не проходять. Ліміти можуть змінитися; перевіряйте [актуальну сторінку цін Neon](https://neon.com/pricing) перед запуском.

Neon — постійне сховище для цього застосунку, але Free quota не є гарантією необмеженого або безперервного сервісу. Відстежуйте споживання і робіть резервні копії важливих даних у межах доступних можливостей тарифу.
