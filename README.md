# Company Profile

Многоязычный сайт-презентация студии с защищённой админкой, портфолио и экспортом в PDF и Word.

## Возможности

- публичный сайт на английском, индонезийском, украинском, немецком и испанском;
- выбор языка при первом посещении;
- защищённая страница `/admin`;
- серверное редактирование названия, контактов и текстов;
- добавление проектов и загрузка скриншотов;
- загрузка логотипа и изменение названия бренда;
- canonical, hreflang, Open Graph, `robots.txt` и многоязычный `sitemap.xml`;
- резервные копии содержимого;
- PDF и Word из актуальных данных;
- расширяемый реестр языков с английским fallback;
- встроенный **Комбайн лидов и аутрича** (xCombine Leadgen & Outreach Hub) в `/admin`.

## Комбайн лидов и аутрича (`/admin` → `06 Комбайн лидов`)

В защищённую админку `/admin` встроен единый B2B Leadgen & Outreach Hub (API под `/api/admin/leadgen/*`, хранение в локальной SQLite WAL базе `data/leadgen.db` без обязательных внешних зависимостей):

- **Сбор и импорт баз**: Google Maps (Google Places API New при наличии `GOOGLE_PLACES_API_KEY` + бесплатный fallback на Overpass/OpenStreetMap), риелторы Украины (`Rieltor.ua` + `ASNU.net`), каталог `UA-Region` по кодам КВЭД, `Hotfrog` (EN / ID), импорт CSV/JSON/TXT (включая выгрузки `gosom`/Apify, `crm-mailing`, `xcombine-leads`) и 1-клик импорт разрешённых баз из соседних папок workspace.
- **Signal-Based Pain Engine**: SSRF-защищённый аудит сайтов (`no_site`, `social_only`, `broken`, `no_https`, `slow`, `no_capture` + извлечение email/Telegram/WhatsApp), поиск жалоб в отзывах, автоматический расчёт `Pain Score` (0–100), выбор оффер-трека и генерация питча (UA / EN / ID).
- **Безопасный аутрич и экспорт**: шаблоны со Spintax (`{a|b}`), anti-spam preflight, проверка MX-записей через Cloudflare DoH, стоп-лист DNC, суточные лимиты и cooldown на корпоративный домен, режим `Dry-Run` по умолчанию, deep-links для WhatsApp/Telegram, отправка email через Resend API или SMTP, а также экспорт (`standard`, `xcombine_mailer`, `ai_caller`, `phones_txt`) с защитой от CSV-инъекций.
- **Режим фокуса**: переключатель `Всё` / `Редактор сайта` / `Фокус: Комбайн` в шапке `/admin`.

### Автотесты

```powershell
python tools/test_admin.py
python tools/test_leadgen.py
python tools/test_admin_browser.py
```

Фирменный пакет XCOMBINE находится в `assets/brand/`: там хранятся векторные
логотипы, компактная версия для шапки, favicon, Apple Touch Icon и социальный
превью-образ. Генератор сайта автоматически публикует эти файлы в
`site/assets/brand/`.

## Локальный запуск

```powershell
python -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\start_admin.ps1
```

Сайт: `http://127.0.0.1:8765/`

Админка: `http://127.0.0.1:8765/admin`

При первом локальном открытии `/admin` приложение попросит создать пароль.

## Запуск в Docker

1. Создайте `.env` на основе `.env.example`.
2. Задайте длинные `ADMIN_PASSWORD` и `SECRET_KEY`.
3. Запустите:

```powershell
docker compose up -d --build
```

Контент и загруженные скриншоты хранятся в Docker volumes `profile_data` и `profile_uploads`.

## Безопасность публичного репозитория

В Git не попадают:

- `.env`;
- `data/` с паролем, контентом и резервными копиями;
- сессионный ключ;
- загруженные пользователем изображения;
- журналы;
- приватные ключи и сертификаты.

Перед публичным запуском задайте `ADMIN_PASSWORD` и `SECRET_KEY` в переменных окружения хостинга. При работе через HTTPS установите `COOKIE_SECURE=1`.

Подробная инструкция по настройке, языкам и публикации находится в [DEPLOY_GUIDE.md](DEPLOY_GUIDE.md).
