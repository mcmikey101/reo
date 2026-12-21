# Схема БД reo

PostgreSQL 16 + pgvector (образ `pgvector/pgvector:pg16`). Модели — `be/app/models/`, миграции — `be/alembic/versions/`.

После REO-57 схема включает организации, пользователей, сессии входа, точки, источники с состоянием сбора и анализа, отчёты CSV-импортов, отзывы, результаты тональности и расширение `vector`. Затронуты Сергей (API), Михаил (сбор данных), Камиль (анализ).

Изменения — только новой миграцией и через PR с пометкой для Сергея, Михаила и Камиля. Влитую миграцию не редактируем.

---

## 1. Общие соглашения

| Что | Правило |
|---|---|
| Имена таблиц | `snake_case`, во множественном числе: `organizations`, `users`, `points` |
| Имена колонок | `snake_case`, в единственном числе |
| Первичный ключ | `id uuid`, генерируется в БД: `DEFAULT gen_random_uuid()`. Результат тональности использует UUID отзыва |
| Внешний ключ | `<сущность>_id`, например `organization_id`. Индекс на каждом FK |
| Время записи | `created_at` и `updated_at` — `timestamptz NOT NULL DEFAULT now()`; `updated_at` обновляет SQLAlchemy при изменении записи. Хранится в UTC, показывается в Europe/Moscow ([data-rules.md](data-rules.md)) |
| Изоляция организаций | Каждая таблица с данными организации имеет `organization_id NOT NULL` → `organizations.id`, напрямую или через родителя (отзыв → точка → организация) |
| Удаление | Зависимые данные удаляются каскадно: `ON DELETE CASCADE`. Удаление точки удаляет её источники и отзывы (решение 10.11) |
| Строки | `varchar(n)` с лимитом из формы на экране; необязательные поля — `NULL`, а не пустая строка |
| Ограничения и индексы | Имена задаются автоматически (`naming_convention` в `be/app/models/base.py`): `pk_<таблица>`, `fk_<таблица>_<колонка>_<куда>`, `ix_<таблица>_<колонка>`, `uq_<таблица>_<колонка>`, `ck_<таблица>_<имя>` |

## 2. ER-диаграмма

```mermaid
erDiagram
    organizations ||--o{ users : "сотрудники"
    users ||--o{ auth_sessions : "сессии входа"
    organizations ||--o{ points : "точки"
    points ||--o{ sources : "источники"
    sources ||--o{ review_imports : "загрузки CSV"
    sources ||--o{ reviews : "отзывы CSV и парсера"
    review_imports o|--o{ reviews : "новые отзывы загрузки"
    reviews ||--o| review_sentiments : "результат тональности"

    organizations {
        uuid id PK
        varchar(120) name
        varchar(120) industry "NULL"
        timestamptz created_at
        timestamptz updated_at
    }
    users {
        uuid id PK
        uuid organization_id FK
        varchar(255) password_hash "NULL"
        varchar(254) email "уникален без учёта регистра"
        varchar(120) name
        timestamptz created_at
        timestamptz updated_at
    }
    auth_sessions {
        uuid id PK
        uuid user_id FK
        varchar(64) token_hash UK
        timestamptz expires_at
        timestamptz created_at
        timestamptz updated_at
    }
    points {
        uuid id PK
        uuid organization_id FK
        varchar(120) name
        varchar(250) address
        varchar(60) category "NULL"
        timestamptz created_at
        timestamptz updated_at
    }
    sources {
        uuid id PK
        uuid point_id FK
        varchar(20) kind "csv или parser"
        varchar(120) name
        varchar(60) platform "NULL"
        text url "NULL"
        varchar(20) status
        timestamptz last_collected_at "NULL"
        text last_error "NULL"
        uuid collection_run_id "NULL"
        timestamptz collection_lease_until "NULL"
        uuid analysis_run_id "NULL"
        timestamptz analysis_lease_until "NULL"
        boolean analysis_failed
    }
    review_imports {
        uuid id PK
        uuid source_id FK
        integer total
        integer imported
        integer duplicates
        integer rejected
        jsonb errors
    }
    reviews {
        uuid id PK
        uuid source_id FK
        uuid import_id FK "NULL у парсера"
        date date
        text text "NULL у парсера"
        float rating "NULL"
        varchar(255) external_id "NULL"
        text url "NULL"
        varchar(64) dedup_key
    }
    review_sentiments {
        uuid review_id PK, FK
        varchar(20) status
        varchar(40) reason "NULL"
        varchar(20) method "NULL"
        varchar(20) label "NULL"
        float score "NULL"
        text model_version "NULL"
    }
```

## 3. Таблицы

Таблицы содержат `created_at` и `updated_at`. Первичный ключ `id` используется везде, кроме `review_sentiments`, где ключом служит `review_id`.

### `organizations` — организация

Бизнес-клиент: сеть кафе, магазинов, клиник. Создаётся при регистрации или seed-скриптом `be/app/seed.py` (REO-27): две демо-организации с точками.

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `name` | `varchar(120)` | нет | Название организации |
| `industry` | `varchar(120)` | да | Отрасль — необязательное текстовое поле в настройках (P1) |

### `users` — пользователь

Сотрудник организации. Один пользователь — одна организация; ролей и приглашений в MVP нет.

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `organization_id` | `uuid` | нет | FK → `organizations.id`, `ON DELETE CASCADE`, индекс `ix_users_organization_id` |
| `email` | `varchar(254)` | нет | Логин. Уникален без учёта регистра: индекс `uq_users_email_lower` по `lower(email)`. Бэкенд сохраняет email в нижнем регистре |
| `name` | `varchar(120)` | нет | Имя, редактируется в профиле |
| `password_hash` | `varchar(255)` | да | Argon2id. У прежних пользователей и демо-записей без пароля вход закрыт |

### `auth_sessions` — сессии входа

Миграция `d0eaeb3d8421` после `abdc149f5bc6` добавляет поле пароля и таблицу сессий с общими полями UUID и времени. Существующие данные сохраняются. Откат удаляет пароли и сессии.

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `user_id` | `uuid` | нет | FK на users.id с индексом и каскадным удалением |
| `token_hash` | `varchar(64)` | нет | Уникальный SHA-256 случайного значения cookie |
| `expires_at` | `timestamptz` | нет | Индексированный срок действия. Выход удаляет сессию, вход очищает просроченные записи |

### `points` — точка

Филиал организации (экран M1).

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `organization_id` | `uuid` | нет | FK → `organizations.id`, `ON DELETE CASCADE`, индекс `ix_points_organization_id` |
| `name` | `varchar(120)` | нет | Название |
| `address` | `varchar(250)` | нет | Адрес |
| `category` | `varchar(60)` | да | Категория, используется в фильтре выборки (S1) |

Уникальности нет: одинаковый адрес допустим, совпадение названия и адреса — только предупреждение в интерфейсе.

### `sources` — источник отзывов

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `point_id` | `uuid` | нет | FK → `points.id`, CASCADE, индекс |
| `kind` | `varchar(20)` | нет | CHECK: `csv` или `parser` |
| `name` | `varchar(120)` | нет | Для CSV — «Импорт CSV», для парсера — название подключения |
| `platform` | `varchar(60)` | да | Площадка парсера; CSV — `null` |
| `url` | `text` | да | Страница точки на площадке; CSV — `null` |
| `status` | `varchar(20)` | нет | `checking`, `collecting`, `ok`, `error`, `paused`; по умолчанию `ok` |
| `last_collected_at` | `timestamptz` | да | Время последнего получения новых отзывов |
| `last_error` | `text` | да | Последняя ошибка подключения или сбора |
| `collection_run_id` | `uuid` | да | Идентификатор выполняющейся попытки. Результат может записать только та попытка, которой всё ещё принадлежит источник. |
| `collection_lease_until` | `timestamptz` | да | Срок владения попыткой. Продлевается перед запросом страницы. По истечении срока сбор можно запустить заново. |
| `analysis_run_id` | `uuid` | да | Идентификатор попытки анализа отзывов площадки. |
| `analysis_lease_until` | `timestamptz` | да | Срок владения попыткой анализа. Продлевается при обработке пачек. После истечения срока можно начать новую попытку. |
| `analysis_failed` | `boolean` | нет | Попытка завершилась внутренней ошибкой. По умолчанию `false`. Ошибки отдельных отзывов хранятся в `review_sentiments`. |

Частичный уникальный индекс `uq_sources_csv_point` на `point_id WHERE kind = 'csv'` гарантирует один CSV-источник точки. `uq_sources_parser_point_platform` на `(point_id, platform) WHERE kind = 'parser'` гарантирует одно подключение каждой площадки к точке. Оба правила действуют и при одновременных запросах. API точек вычисляет `sources_count` и `data_status` по подключениям точки при чтении. [Контракт API](api-contract.md#21-объект-point)

Миграция `cd32c0ef4e43` добавляет поля попытки сбора и индекс площадки. Сбор Яндекс Карт записывает новые отзывы и успешный статус одной транзакцией после получения всех доступных страниц. При ошибке сохраняется причина, прежние отзывы остаются доступны.

Миграция `abdc149f5bc6` добавляет поля попытки анализа. API вычисляет состояние анализа по этим полям и результатам сохранённых отзывов. Для отзывов, собранных до миграции, повтор использует уже сохранённые результаты. Анализ CSV-импорта использует поля в `review_imports`.

### `review_imports` — отчёт CSV-импорта

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `source_id` | `uuid` | нет | FK → `sources.id`, CASCADE, индекс |
| `total`, `imported`, `duplicates`, `rejected` | `integer` | нет | Счётчики ответа API, CHECK: неотрицательные и `total = imported + duplicates + rejected` |
| `errors` | `jsonb` | нет | Массив ошибок `{row, field, code, message}`, включая ошибки полностью отклонённой загрузки |
| `analysis_run_id` | `uuid` | да | Идентификатор текущей фоновой попытки анализа, защищает от записей устаревшей попытки |
| `analysis_lease_until` | `timestamptz` | да | Срок владения попыткой, продлевается при обработке пачек. Просроченную попытку можно заменить через API |
| `analysis_failed` | `boolean` | нет | Последняя попытка завершилась внутренней ошибкой, по умолчанию `false` |

`id` этой записи возвращается как `import_id`. Каждый структурно корректный файл создаёт новый отчёт, даже при нуле новых отзывов. Сырые файлы и имена авторов не сохраняются. Уникальная пара `(id, source_id)` служит целью составного FK из `reviews`.

### `reviews` — общая таблица отзывов CSV и парсера

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `source_id` | `uuid` | нет | FK → `sources.id`, CASCADE, индекс; точка определяется через источник |
| `import_id` | `uuid` | да | Индекс; составной FK `(import_id, source_id)` → `review_imports(id, source_id)`, CASCADE: импорт и отзыв обязательно принадлежат одному источнику |
| `date` | `date` | нет | День публикации по Europe/Moscow. В выдаче Яндекс Карт доступно только `updatedTime`, поэтому для новых отзывов сохраняется день этого времени. |
| `text` | `text` | да | CSV требует непустой текст. Парсер сохраняет `null`, если текста нет. |
| `rating` | `double precision` | да | CHECK: 1–5 включительно; пустая оценка — `null` |
| `external_id` | `varchar(255)` | да | Идентификатор отзыва площадки; CSV — `null` |
| `url` | `text` | да | Ссылка на оригинал; CSV — `null` |
| `dedup_key` | `varchar(64)` | нет | SHA-256 ключа идентичности в источнике |

Уникальность `(source_id, dedup_key)` исключает дубли на уровне БД. Для CSV ключ — SHA-256 от JSON-массива `[date в ISO, нормализованный text, rating как float либо null]` (`ensure_ascii=False`, `separators=(",", ":")`, UTF-8). Для Яндекс Карт ключ строится по `["external_id", reviewId]`. Записи без корректного `reviewId` или времени пропускаются. Для записи отзыва нужен текст или оценка. Уже сохранённый отзыв с тем же `reviewId` сохраняет первоначально полученные значения. Два разных источника не дедуплицируются между собой. Ссылка на оригинал формируется по образцу кнопки «Поделиться» из ID карточки и публичного идентификатора автора. Полный профиль автора и контакты не сохраняются.

CSV сохраняет `import_id` только у новых отзывов, парсер — `null`. Повторный импорт не переносит существующий отзыв в новую загрузку. Отчёт, новые отзывы и источник фиксируются одной транзакцией; ошибка сохранения не оставляет частичного результата. Удаление точки каскадно удаляет источник, отчёты импортов и отзывы.

`sources`, `review_imports` и `reviews` получают организацию через `sources.point_id → points.organization_id`. Чтение проверяет принадлежность точке текущей организации. Анализ CSV выбирает отзывы по `reviews.import_id`, а анализ сборщика — отзывы площадки по `reviews.source_id`.

### `review_sentiments` — результат анализа тональности

| Колонка | Тип | NULL | Описание |
|---|---|---|---|
| `review_id` | `uuid` | нет | PK и FK → `reviews.id`, CASCADE |
| `status` | `varchar(20)` | нет | `done` (ML вернул `ok`), `skipped`, `error` |
| `reason` | `varchar(40)` | да | Причина пропуска от ML или код ошибки запроса, например `ml_http_503` |
| `method`, `label` | `varchar(20)` | да | Метод `model` или `rating`; метка `positive`, `neutral` или `negative` |
| `p_pos`, `p_neu`, `p_neg` | `double precision` | да | Вероятности классов для `done` |
| `score` | `double precision` | да | Число от −1 до 1 для `done` |
| `model_version` | `text` | да | Версия из ответа ML для `done` и `skipped` |
| `analyzed_at` | `timestamptz` | да | Время получения результата `done` или `skipped` |

Организация определяется через отзыв и его источник. Отсутствие строки означает, что результата пока нет. Первичный ключ защищает от дублей, в том числе при параллельных запусках. Повтор может заменить строку со статусом `error`. Удаление отзыва удаляет его результат.

## 4. Расширения

| Расширение | Зачем | Где создаётся |
|---|---|---|
| `vector` (pgvector) | Эмбеддинги отзывов для выделения проблем клиентов (E6) | Первая миграция: `CREATE EXTENSION IF NOT EXISTS vector`. При откате миграции не удаляется |

`gen_random_uuid()` встроена в PostgreSQL 13+, расширение `pgcrypto` не нужно.

## 5. Что появится дальше

| Эпик | Таблицы | Автор |
|---|---|---|
| E2 (REO-8), после REO-34 | Парсер, управление источниками, фоновые задачи сбора. Источники, отзывы и отчёты CSV-импортов уже добавлены | Михаил |
| E3 (REO-9), после REO-36 | Агрегаты по (точка, источник, день). Результаты тональности уже сохраняются | Камиль |
| E6 | Эмбеддинги (`vector`) и группы проблем клиентов | Артём, Камиль |

## 6. Миграции

- Миграции применяются при старте контейнера `api`: `alembic upgrade head`, затем запуск uvicorn. Если БД недоступна или миграция упала, контейнер завершается.
- Новая миграция: изменить модели в `be/app/models/` → `alembic revision --autogenerate -m "что изменилось"` → проверить сгенерированный файл (autogenerate не видит всего: расширения, данные, переименования) → `alembic upgrade head` и `alembic downgrade -1` на локальной БД.
- Две миграции от одной родительской (параллельные ветки) — после слияния второй PR перебазирует свою миграцию на новую голову (`down_revision`). В `main` всегда одна голова: `alembic heads`.

Команды и тесты миграций — в [be/README.md](../be/README.md#миграции).
