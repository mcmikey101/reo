# be — бэкенд API

API reo: Python 3.11, FastAPI, SQLAlchemy 2 (драйвер psycopg 3), Alembic, PostgreSQL 16 + pgvector.

Отвечают:
- Сергей Косарев — то, что **читает и отдаёт** данные фронту: каркас API, точки, дашборд, отзывы, выгрузки;
- Михаил Подъельников — то, что **записывает** данные в БД: инфраструктура, источники (парсинг и CSV), конвейер к ML-сервису, фоновые задачи.

- Порт: 8000.
- Единственная часть, которая работает с БД и вызывает ML-сервис.
- Зависимости — `requirements.txt` (рантайм, pytest и ruff), линтер — ruff.
- Dockerfile бэкенда лежит в этой папке.

Соглашения — в [../docs/conventions.md](../docs/conventions.md).

## Структура

Структуру задаёт Сергей, Михаил следует ей. Изменения структуры — через PR с пометкой для обоих.

```
be/
├── app/
│   ├── main.py          # создание приложения: CORS, подключение роутеров
│   ├── config.py        # настройки из переменных окружения (Settings)
│   ├── db.py            # engine и сессии SQLAlchemy, зависимость get_db
│   ├── deps.py          # общие зависимости FastAPI: get_current_user, Scope
│   ├── scope.py         # OrgScope — доступ к данным организации текущего пользователя
│   ├── errors.py        # ошибки приложения (NotFoundError…) и их ответы по контракту
│   ├── seed.py          # демо-данные: python -m app.seed
│   ├── routers/         # HTTP-слой: эндпоинты, без бизнес-логики
│   ├── schemas/         # Pydantic-схемы запросов и ответов
│   ├── services/        # бизнес-логика: что делает эндпоинт
│   ├── models/          # модели SQLAlchemy — таблицы БД; base.py — Base и общие поля
│   └── clients/         # клиенты внешних сервисов: ML-сервис, площадки отзывов
├── alembic/             # миграции БД: env.py, versions/
├── alembic.ini          # настройки Alembic
├── tests/               # тесты pytest
├── Dockerfile
├── pyproject.toml       # настройки ruff и pytest
└── requirements.txt
```

| Каталог | Что кладём | Чего не кладём |
|---|---|---|
| `routers/` | Эндпоинты: путь, метод, параметры, `response_model`, зависимости | Запросы к БД, вызовы ML, вычисления |
| `schemas/` | Pydantic-модели входа и выхода API. Это контракт для фронта, его видно в `/docs` | Модели SQLAlchemy |
| `services/` | Логика фичи: запросы к БД через сессию, вызовы `clients/`, расчёты | HTTP-детали (коды ответов, заголовки) |
| `models/` | Таблицы SQLAlchemy по [../docs/db-schema.md](../docs/db-schema.md): наследуют `Base`, `UUIDPrimaryKeyMixin`, `TimestampMixin`; каждая таблица с данными организации связана с `organizations`. Новую модель импортируем в `models/__init__.py` | Pydantic-схемы |
| `clients/` | Исходящие HTTP-вызовы: `ml.py` — ML-сервис по `docs/ml-contract.md`, парсеры площадок | Работу с БД |
| `alembic/` | Миграции. Схема меняется только новой миграцией (см. [«Миграции»](#миграции)) | Правки уже влитых миграций |
| `tests/` | `test_<фича>.py`, общие фикстуры — в `conftest.py` | — |

### Как добавить новую фичу

Для фичи заводим файлы с одним именем в каждом слое. Пример для точек:

```
app/routers/points.py    # router = APIRouter(prefix="/points", tags=["points"])
app/schemas/points.py    # PointCreate, PointUpdate, PointOut
app/services/points.py   # list_points(scope), create_point(scope, ...)
app/models/point.py      # class Point(Base)
tests/test_points.py
```

Роутер подключаем в `app/main.py`: `app.include_router(points.router)`.

### Данные организации: `Scope`

Все запросы к данным фильтруются по организации текущего пользователя. Фильтр не пишем вручную: эндпоинт получает зависимость `Scope` из `app/deps.py` и передаёт её в сервис, а сервис работает с данными через `OrgScope` (`app/scope.py`):

```python
# routers/points.py
@router.get("/{point_id}", response_model=PointOut)
def get_point(point_id: UUID, scope: Scope):
    return points_service.get_point(scope, point_id)


# services/points.py
def get_point(scope: OrgScope, point_id: UUID) -> Point:
    return scope.get(Point, point_id, message="Точка не найдена")  # чужая или нет → 404


def list_points(scope: OrgScope) -> list[Point]:
    return list(scope.db.scalars(scope.select(Point).order_by(Point.name)))


def create_point(scope: OrgScope, data: PointCreate) -> Point:
    point = scope.add(Point(**data.model_dump()))  # organization_id ставит scope
    scope.db.commit()
    return point
```

| Метод | Что делает |
|---|---|
| `scope.select(Model)` | `select(Model)` с условием по организации, дальше — свои `where`, `order_by` |
| `scope.get(Model, id)` | Запись своей организации, иначе `NotFoundError` → `404 not_found` (чужая запись для API не существует) |
| `scope.add(obj)` | Ставит `organization_id` и добавляет запись в сессию |
| `scope.db` | Сессия запроса: commit, delete и запросы к таблицам без своего `organization_id` |

- `organization_id` не берём из запроса и не отдаём в ответе ([api-contract.md](../docs/api-contract.md#12-организация-и-доступ)).
- У таблиц, связанных с организацией через родителя (отзыв → точка), своего `organization_id` нет, и `scope.select(Review)` бросит `TypeError`. Такие таблицы фильтруем join'ом с родителем: `select(Review).join(Point).where(Point.organization_id == scope.organization_id)`.
- Сервисы бросают ошибки из `app/errors.py` (`NotFoundError`), а не `HTTPException`: ответ в формате контракта собирает общий обработчик.

## Вход и демо-данные (REO-57)

После миграций откройте `/register` на фронтенде, создайте аккаунт и войдите. Для Swagger выполните `POST /auth/register` и `POST /auth/login` на том же хосте. Браузер сохранит cookie на семь дней. `GET /auth/me` проверяет сессию, `POST /auth/logout` завершает её. [Контракт](../docs/api-contract.md#11-регистрация-вход-и-выход-reo-57)

Контейнер выполняет `python -m app.seed` при старте. Две демо-организации нужны для тестов изоляции. Их пользователи и существующие аккаунты без пароля не могут войти. Регистрация создаёт собственную пустую организацию.

Для HTTPS установите `COOKIE_SECURE=true`. Список разрешённых адресов фронтенда задаётся в `CORS_ORIGINS` массивом JSON, например `["http://localhost:5173"]`.

## Настройки (REO-61)

После входа в Swagger вызовите `GET /settings`. Отправьте `PATCH /settings` с телом `{"profile":{"name":"Анна"},"organization":{"industry":"Общепит"}}`. Повторный GET покажет новое имя и отрасль с прежним названием организации. Для очистки отрасли отправьте `{"organization":{"industry":null}}`. [Поля и ошибки API](../docs/api-contract.md#12-профиль-и-настройки-организации-reo-61-p1)

## Переменные окружения

| Переменная | Значение |
|---|---|
| `DATABASE_URL` | Строка подключения к PostgreSQL. Подходит `postgresql://user:pass@host:5432/db`: схема сама заменяется на `postgresql+psycopg://`. Хост `db` — внутри Docker Compose, `localhost` — при запуске вне Docker |
| `ML_URL` | Адрес ML-сервиса, по умолчанию `http://ml:8001` |

CORS разрешает `http://localhost:5173` (фронтенд).

## `GET /health`

```json
{"status": "ok", "db": "ok|error", "ml": "ok|loading|error"}
```

- Всегда отвечает кодом 200: раз API ответил, он работает.
- `db` — результат `SELECT 1` в PostgreSQL.
- `ml` — готовность модели по `GET {ML_URL}/v1/health`. Ответ `200` со
  статусом `ok` означает, что модель готова, а `503` со статусом
  `loading` — что она ещё загружается.
- Таймаут каждой проверки — 2 секунды, проверки идут параллельно.
- Если БД или ML недоступны, соответствующее поле становится `error`, эндпоинт не падает.

## Запуск

Локально, нужен Python 3.11:

```bash
cd be
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export DATABASE_URL=postgresql://user:pass@localhost:5432/reo   # Windows PowerShell: $env:DATABASE_URL="..."
export ML_URL=http://localhost:8001
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 8000
```

Swagger: http://localhost:8000/docs.

Проверки перед PR:

```bash
ruff check .
ruff format --check .
pytest
```

В Docker (весь проект поднимается через `docker-compose.yml` в корне — REO-18):

```bash
docker build -t reo-api be/
docker run --rm -p 8000:8000 -e DATABASE_URL=... -e ML_URL=... reo-api
```

Контейнер при старте выполняет `alembic upgrade head` и `python -m app.seed`, затем запускает uvicorn. Если БД недоступна или один из шагов упал, контейнер завершается с ошибкой (fail fast): API не работает на устаревшей схеме.

## Импорт CSV (REO-34)

`POST /imports/csv` принимает `multipart/form-data`: `point_id` своей организации и `file` (UTF-8, до 10 МиБ). Отправка подтверждает сохранение корректных записей. Шаблон:

```csv
date,text,rating
2026-11-20,"Вкусный кофе, быстро обслужили",5
2026-11-21,Без оценки,
```

Пример запроса и ответа для фронтенда — [контракт API, раздел 5](../docs/api-contract.md#5-импорт-отзывов-из-csv-reo-34). Формат и правила дублей — [data-rules.md](../docs/data-rules.md#импорт-csv). Создайте точку после входа и возьмите её UUID из ответа `POST /points`.

Бэкенд сохраняет отчёт `review_imports` и возвращает `import_id`, `source_id`, счётчики и ошибки строк. У точки один CSV-источник. Повторная запись в нём не создаётся, даже при двух одновременных запросах. Повторный файл создаёт новый отчёт с `imported: 0`; существующие отзывы сохраняют прежний `import_id`.

Загрузка не вызывает ML. Парсер использует те же `sources` и `reviews`, у его отзывов `import_id = null`.

`tests/test_csv_parser.py` проверяет формат и предел размера без БД. `tests/test_imports.py` проверяет API, изоляцию, дубли, конкурентные загрузки, атомарность и каскадное удаление на PostgreSQL; для них требуется `TEST_DATABASE_URL`, как для тестов миграций ниже.

## Подключение и анализ отзывов Яндекс Карт (REO-43, REO-44)

После применения миграций отправьте через Swagger `POST /sources` с UUID точки, `platform: yandex_maps` и полной или короткой ссылкой на карточку. Запрос сразу запускает сбор. Проверяйте `GET /sources/{source_id}` до `ok` или `error`. Повторный сбор запускает `POST /sources/{source_id}/collect`. Примеры запросов и ответов есть в [контракте API](../docs/api-contract.md#9-источники-и-сбор-отзывов-reo-43).

Один процесс API выполняет до четырёх сборов и до четырёх анализов источников одновременно в отдельных пулах. Каждый сбор считывает до 600 доступных отзывов. При повторе отзывы с тем же `reviewId` сохраняют прежние значения. `last_collected_at` обновляется, когда появляются новые строки.

Анализ запускается автоматически после сохранения отзывов. Чтобы проверить готовность ML, вызовите `GET /v1/health` на порту 8001 и дождитесь `status: ok`. Запрашивайте `GET /sources/{source_id}` до `analysis.status: done` или `error`. После ошибки анализа отправьте `POST /sources/{source_id}/analysis`, чтобы обработать отзывы без результата или с ошибкой. Сохранённые метки доступны в `GET /reviews`, а индекс на основе `score` — в `GET /dashboard` с фильтром `source_ids` и нужным периодом.

Для запуска анализа из консоли понадобится UUID организации. Администратор может получить его в PostgreSQL по email пользователя, под которым создали источник или загрузили CSV. Подставьте этот email в запрос.

```sql
SELECT organization_id FROM users WHERE lower(email) = lower('anna@example.org');
```

Из корня репозитория выполните:

```powershell
$sourceId = "UUID из ответа POST /sources"
$organizationId = "UUID организации из запроса к PostgreSQL"
docker compose exec api python -m app.analyze_source $sourceId --organization-id $organizationId
```

При локальном запуске из `be/` используйте `python -m app.analyze_source <source_id> --organization-id <UUID>`. Команда выбирает отзывы источника указанной организации без результата или с ошибкой, выводит `done`, `skipped`, `error` и возвращает код 1 при ошибках или уже запущенном анализе.

## Анализ тональности импорта (REO-36, REO-37)

Загрузите CSV через `POST /imports/csv` и скопируйте `import_id` из ответа. После старта ML дождитесь ответа `status: ok` от `GET /v1/health` на порту 8001. Вызовите `POST /imports/{import_id}/analysis`, затем запрашивайте `GET /imports/{import_id}/analysis` до статуса `done` или `error`. Примеры ответов — в [контракте API](../docs/api-contract.md#6-анализ-csv-импорта-reo-37).

При остановке процесса API прерванный запуск считается ошибкой через 15 минут после последнего продления при обработке пачки. Повторный `POST` продолжает анализ с сохранённых результатов.

Каждый процесс API выполняет до четырёх анализов одновременно в отдельном пуле. Если все обработчики заняты, новый запуск получает `503 analysis_busy`. Запросы статуса продолжают работать.

Для запуска без HTTP получите UUID организации по email, как описано в предыдущем разделе, и выполните из корня репозитория:

```powershell
$importId = "UUID из ответа POST /imports/csv"
$organizationId = "UUID организации из запроса к PostgreSQL"
docker compose exec api python -m app.analyze_import $importId --organization-id $organizationId
```

При локальном запуске из `be/` используйте `python -m app.analyze_import <import_id> --organization-id <UUID>`. Обе консольные команды анализа работают с доступом администратора к БД. Без `--organization-id` используется демо-организация «Зерно». Чужой и отсутствующий импорт дают одинаковое сообщение «Импорт не найден». Статус запуска виден через API. Если анализ этого импорта уже выполняется, команда завершится с кодом 1.

Бэкенд отправляет до 32 отзывов за запрос и уменьшает пачку, если в неё попадает длинный текст. При таймауте чтения или ответе `413` или `504` команда уменьшает число отзывов в запросе вдвое и продолжает с тех же записей. Для отдельного отзыва таймаут чтения составляет 120 секунд. В ML отправляются первые 10 000 символов, как предусмотрено контрактом.

Команда выводит итоговые счётчики `done`, `skipped`, `error` по выбранному импорту. Для пустого импорта все счётчики равны нулю. Результаты и коды причин сохраняются в [`review_sentiments`](../docs/db-schema.md#review_sentiments--результат-анализа-тональности). При ошибке пачки команда печатает код причины, продолжает обработку и завершает работу с кодом 1, если у импорта остались ошибки. Повторите ту же команду после восстановления ML: она обработает отзывы без результата и со статусом `error`. Результаты `done` и `skipped` сохраняются.

## Миграции

Схема и соглашения — [../docs/db-schema.md](../docs/db-schema.md). Alembic берёт строку подключения из `DATABASE_URL`. Команды — из папки `be/`:

```bash
alembic upgrade head                                  # применить все миграции
alembic downgrade -1                                  # откатить последнюю
alembic current                                       # текущая версия БД
alembic heads                                         # головы: в main всегда одна
alembic revision --autogenerate -m "add sources"      # новая миграция по изменённым моделям
```

Порядок изменения схемы:

1. Изменить или добавить модель в `app/models/`, новую — импортировать в `app/models/__init__.py`.
2. `alembic revision --autogenerate -m "…"` — файл появится в `alembic/versions/` с датой в имени и отформатируется ruff.
3. Проверить файл руками: autogenerate не видит расширения, данные, переименования колонок и таблиц.
4. `alembic upgrade head`, `alembic downgrade -1`, снова `alembic upgrade head` на локальной БД.
5. Обновить `docs/db-schema.md` в том же PR, пометить Сергея, Михаила и Камиля.

Влитую в `main` миграцию не редактируем — только новая миграция.

### Тесты миграций

`tests/test_migrations.py` применяет и откатывает миграции на настоящем PostgreSQL + pgvector и проверяет, что модели совпадают с миграциями. `tests/test_org_scope.py` на той же БД проверяет seed и изоляцию организаций; каждый тест работает в транзакции, которая откатывается. Без `TEST_DATABASE_URL` эти тесты пропускаются. Нужна **отдельная** БД — тесты удаляют все таблицы:

```bash
docker run -d --name reo-db-test -e POSTGRES_PASSWORD=reo -e POSTGRES_DB=reo_test -p 55432:5432 pgvector/pgvector:pg16
export TEST_DATABASE_URL=postgresql://postgres:reo@localhost:55432/reo_test   # PowerShell: $env:TEST_DATABASE_URL="..."
pytest
docker rm -f reo-db-test
```
