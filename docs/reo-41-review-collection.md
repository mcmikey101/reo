# REO-41 — сбор отзывов 2ГИС через RocketData

## Решение и результат проверки

Для первого сборщика выбираем **2ГИС через RocketData API**. Это продолжение [REO-39](reo-39-review-sources.md). RocketData должен связать филиал со страницей 2ГИС. У reo при подключении будет URL карточки и подтверждённая пара `company_id` / `catalog_id`. Одна ссылка на карточку не даёт доступа к отзывам через API.

7 декабря 2026 года `GET /public/v1/catalogs/` вернул HTTP 200 и каталог `id=2`, `name=2ГИС`. `GET /public/v4/reviews/` без токена вернул HTTP 401 с `WWW-Authenticate: Token`. В публичном снимке карточки [«Московский Кремль»](https://2gis.ru/moscow/firm/4504128908445240/tab/reviews) есть тексты отзывов и счётчик филиала. Принадлежность этой карточки доступной нам точке RocketData не установлена. Счётчик на карточке не показывает, сколько записей и за какой период вернёт API.

**Проверка через выбранный API на реальной точке открыта.** Без токена и подключённой точки пока неизвестны число записей, фактическая глубина, доля пустых `origin_id` и стабильность этих ID. Локальный пример прохода страниц и нормализации проверяется на синтетических ответах. Для годовой сезонности reo требуется не менее двух лет истории. [Правила прогноза](data-rules.md#6-прогноз-и-тренды)

## Подключение и повторение проверки

1. Получить у владельца кабинета доступ на чтение отзывов и `company_id` уже подключённой точки. В `GET /public/v1/ccl/?company_ids=<company_id>&catalog_ids=2` сверить `origin_url` с нужной карточкой. `company_id` относится к RocketData, ID в URL карточки относится к 2ГИС. [Swagger RocketData](https://api.rocketdata.io/public/swagger-ui/)
2. Запустить [пример выгрузки](../be/scripts/probe_rocketdata_reviews.py) из `be/` с Python 3.11 или новее. Если у Python на Windows отсутствует база часовых поясов, установить `tzdata`. Токен хранится в переменной среды `ROCKETDATA_TOKEN`. Для разового запуска в PowerShell его можно ввести в поле пароля. В `$companyId` подставить подтверждённый ID.

   ```powershell
   $companyId = 123
   $env:ROCKETDATA_TOKEN = (Get-Credential -UserName 'RocketData' -Message 'Введите токен в поле пароля').GetNetworkCredential().Password
   $first = Join-Path $env:TEMP "reo41-$companyId-first.csv"
   python scripts/probe_rocketdata_reviews.py --company-id $companyId --output $first
   ```

3. Записать из сводки количество страниц, записей, дублей, пропусков полей, отклонений, первую и последнюю дату и `history_days` с включением обеих дат. Запрос охватывает видимые неудалённые отзывы одной точки без фильтра по дате. Сверить объём с доступным в кабинете счётчиком той же точки и того же каталога, если счётчики сопоставимы. CSV можно опустить для проверки только по сводке.
4. Повторить выгрузку в новый файл. Первое сравнение ниже выводит отзывы с ключами, которых не было в первом снимке. Второе показывает смену ID площадки при прежнем ID RocketData. Новые публикации между запусками допустимы. Если смена ID произошла, проверить причину до запуска сборщика.

   ```powershell
   $second = Join-Path $env:TEMP "reo41-$companyId-second.csv"
   python scripts/probe_rocketdata_reviews.py --company-id $companyId --output $second
   $before = @(Import-Csv -LiteralPath $first -Encoding UTF8)
   $after = @(Import-Csv -LiteralPath $second -Encoding UTF8)
   $knownKeys = @($before | ForEach-Object { $_.dedup_key })
   $after | Where-Object { $_.dedup_key -notin $knownKeys } | Select-Object rocketdata_id, external_id
   $knownIds = @{}
   $before | ForEach-Object { $knownIds[$_.rocketdata_id] = $_.external_id }
   $after | Where-Object {
       $knownIds.ContainsKey($_.rocketdata_id) -and $knownIds[$_.rocketdata_id] -cne $_.external_id
   } | Select-Object rocketdata_id, external_id
   Remove-Item Env:ROCKETDATA_TOKEN
   ```

Команды создают новые CSV в системной временной папке. Для следующих запусков нужно выбрать свободные имена. Экспорт содержит поля для проверки будущего сборщика. Импорт CSV в интерфейсе reo принимает отдельный формат `date,text,rating`. [Правила CSV](data-rules.md#импорт-csv)

## Запрос и ограничения

- `GET https://api.rocketdata.io/public/v4/reviews/?company_ids=<company_id>&catalog_ids=2&target=company&is_hidden=false&in_trash=false&per_page=50` с заголовком `Authorization: Token <токен>`. В опыте используем 50 записей на страницу. Максимум страницы и лимит запросов для аккаунта предстоит уточнить. При HTTP 429 или другой ошибке пример останавливается; CSV создаётся после чтения всех страниц.
- Ответ содержит `results`, `next`, `previous`, `per_page`. Пример передаёт курсор `next` следующему запросу с исходными фильтрами до конца выдачи. Проверяет `company.id` и `catalog_id` каждой записи. Поломка формата страницы, чужая точка или повтор курсора прерывают выгрузку.
- `date_gte` и `date_lte` доступны для выборки по периоду. Для первой выгрузки они опущены, чтобы измерить всю доступную историю. `updated_at_gte` относится к журналу изменений, его записи хранятся 90 дней. По документации некоторые аккаунты получают HTTP 400 с этим фильтром. Первичную выгрузку делаем полной; способ инкрементальной синхронизации проверяем отдельно после получения доступа. [Схема запросов и ответов](https://api.rocketdata.io/public/schema/?format=json)
- Условия хранения, анализа и отображения отзывов уточняются для конкретного договора. Публичный Places API 2ГИС выдаёт статистику и признак наличия отзывов. Веб-карточка имеет собственные условия автоматизированного сбора. [Правила RocketData](https://rocketdata.ru/terms_of_use) · [Документация Places API](https://docs.2gis.com/api/search/places/examples/filtering) · [Соглашение 2ГИС](https://law.2gis.ru/rules/)

## Поля и дедупликация в reo

| RocketData | Куда записываем |
| --- | --- |
| `company.id`, `catalog_id`, `location_url` | Проверенная привязка к точке организации. У `sources` будут `kind=parser`, `platform=2gis`, `url` карточки. Связь с `company_id` и каталогом потребуется хранить в конфигурации будущего сборщика. |
| `created_in_catalog` | `reviews.date`. Привести время публикации со смещением к календарному дню в `Europe/Moscow`. |
| `comment` | `reviews.text`. Убрать крайние пробелы, привести переводы строк к LF. Пустой текст становится `null`. |
| `rating` | `reviews.rating`. Число от 1 до 5 или `null`. Для сохранения отзыва нужен текст или оценка. |
| `origin_id` | `reviews.external_id`. Строковый ID 2ГИС, может отсутствовать. |
| `origin_url` | `reviews.url`. Ссылка на оригинал, если дана. |
| `id` | Внутренний ID RocketData. В примере экспортируется как `rocketdata_id` для сверки двух снимков. |

Отзыв привязывается к `reviews.source_id`, `reviews.import_id` для автоматического источника остаётся `null`. Авторы, контакты, заметки и вложенные ответы в `reviews` не передаются. Общая схема описана в [db-schema.md](db-schema.md#reviews--общая-таблица-отзывов-csv-и-парсера).

1. Вычислить `dedup_key` как SHA-256 от компактного JSON-массива в UTF-8 с `ensure_ascii=False` и `separators=(",", ":")`. При наличии `origin_id` массив имеет вид `["external_id", "review-A"]`. При пустом `origin_id` используем `[date в ISO, нормализованный text, rating как float или null]`.
2. При записи применить `ON CONFLICT (source_id, dedup_key) DO NOTHING RETURNING id`. Новыми считаются только вставленные строки. Ключи сравниваются в пределах одного источника. При изменении текста или оценки и прежнем `origin_id` той же новой записи не появится. Без `origin_id` отредактированный отзыв может получить новый ключ, а разные отзывы с одинаковыми датой, текстом и оценкой могут совпасть. Долю таких записей нужно измерить в пилоте.
3. При запуске фонового сбора проверять принадлежность точки и источника организации. Перевести источник в `collecting`, после успешного сбора в `ok`, при сбое в `error` с `last_error`. `last_collected_at` меняется при вставке новых отзывов. Порядок обновления или удаления уже сохранённых записей предстоит выбрать после проверки реальной выдачи. [Схема источников](db-schema.md#sources--источник-отзывов) · [Статусы](data-rules.md#7-источники-и-статусы)

## Проверка примера без токена

Из `be/` можно запустить тесты на двух синтетических страницах.

```powershell
python -m unittest discover -s tests -p test_rocketdata_probe.py -v
```

Пример проверяет переход на вторую страницу, перевод UTC-даты в московский день, сохранение оценки без текста, повтор совпавшего ключа, отклонение записей другой точки или каталога и остановку при зацикливании курсора. Проверка реальной выдачи остаётся отдельным критерием REO-41.
