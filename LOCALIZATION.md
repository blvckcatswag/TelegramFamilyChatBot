# Украинская локализация

База d711c6f, после PR #96. В существующих группах остаётся русский. Новая группа получает язык первого назначенного владельца. До назначения используется русский. Личный язык выбирается через /language или настройки. В режиме «Как в Telegram» сохраняется последний известный язык.

## Масштаб и порядок работы

В 128 файлах Python из app и main.py найдено 898 вхождений кириллических строк в 61 файле. После нормализации пробелов и замены выражений в f-строках на {} осталось 781 различное значение. Исключены строки документации и прямые вызовы logger, log и logging. Оценка включает служебные значения и названия. Она не учитывает тексты, которые приходят из внешних сервисов, и подписи только из эмодзи. Одинаковый текст в разных контекстах может требовать разных переводов.

| Этап | Результат и способ проверки |
| --- | --- |
| 1. Язык и меню | Выбор в личке и группе, /start, настройки, переходы по кнопкам обоих языков. Проверить два аккаунта с разными языками в одной группе. |
| 2. Сервисные функции | Помощь, команды Telegram, напоминания, погода, свет, объявления, модерация, ошибки и обратная связь. Проверить перезапуск и смену языка до отправки. |
| 3. Игры | Кот, кактус, уборка, дуэли, рулетка, блэкджек, рейтинги и награды. Проверить активную партию при смене языка, таймеры и суммы выплат. |
| 4. Приёмка | Проверка покрытия каталогов, отсутствие случайных русских фрагментов, SQLite, PostgreSQL, mypy, Ruff, независимое ревью и два клиента Telegram. До полной готовности проверять на тестовом боте. |

## Правила разработки

- Личный выбор хранить отдельно по user_id. Отсутствие записи означает «Как в Telegram». Разбирать первую часть language_code без учёта регистра и с разделителями - или _. Для uk и uk-UA использовать uk, для ru и прочих языков по умолчанию ru. Не затирать выбор при регистрации через middleware. В фоне брать последний известный язык Telegram для адресата.
- Существующим группам сохранить ru. Для новых предлагается язык первого назначенного владельца, до назначения ru. Смена владельца сохраняет язык. Менять Settings.locale может только текущий owner с проверкой в момент записи. Переносить при migrate_chat и проверять обе схемы БД.
- Личные ответы, персональные клавиатуры и всплывающие ответы на нажатие используют язык автора. Общие сообщения, игры, карточки и их кнопки используют язык группы. В Telegram адресованный человеку ответ в группе могут видеть остальные. Личные уведомления о свете используют язык получателя. Задания планировщика выбирают язык при отправке. Не переводить имена и пользовательский текст.
- Два локальных каталога ru и uk с устойчивыми ключами по разделам, именованными параметрами, общим форматированием дат и чисел, формами one/few/many/other. Сверять ключи, переменные и HTML в CI. Проверить 1, 2, 5, 11, 21, 22, 25 и 111. Пример — 1 хвилина, 2 хвилини, 5 хвилин, 11 хвилин, 21 хвилина. Для «через» нужны формы «через 1 хвилину», «через 2 хвилини».
- Тексты кнопок отделить от команд. Принимать прежние и новые подписи через словарь действий, включая HOME_BY_LABEL, не менять callback_data, версии игровых столов и состояния FSM. Для меню команд Telegram предусмотреть локализованные описания. Публичная команда остаётся /bot_svet.
- В app/services/electricity.py вынести смысл статуса и время в данные, чтобы brief_status не зависел от текста перевода. Аналогично отделить ответы хранилища от текста на кнопках. Проверить сообщения ошибок и исключить содержимое переписки из диагностики.
- Внешний переводчик допустим только при подготовке статических фраз. Приложение работает без ключей переводчика. Не отправлять переписку, секреты и реальные пользовательские данные.

## Голос бота

Ориентир для игровых шуток — 35–40 % более дерзких реплик в духе кота. Ошибки, платежи и уведомления о свете формулируем спокойно и точно.

В играх обращаться на «ти». Чередовать короткие шутки и спокойные фразы. По возможности избегать указания пола игрока. В сроках и результатах сохранять точные значения.

| Контекст | Вариант на украинском |
| --- | --- |
| CAT_POSITIVE | 🐈 Кіт наївся й навіть прибрав за собою. Оце так поворот! +1 до порядку. |
| CAT_NEUTRAL | 🐈 Кіт глянув на тебе, потім на миску. Миска його зацікавила більше. |
| CAT_NEGATIVE | 🐈 Кіт насрав посеред кімнати. Каже, то тобі квест. |
| CACTUS_POSITIVE | 🌵 Оце хильнув! Кактус підріс на 1 см. |
| CACTUS_OVERWATER | 🌵 Ще трохи водички — і доведеться купувати кактусу ласти. |
| HOME_ORDER_FULL_PHRASES | 🧹 Та годі вже терти! Тут і так чисто. Можна навіть маму в гості кликати. |
| BJ_NATURAL | 🃏 Оце так роздача! Одразу 21. Блекджек! |
| BJ_BUST | 💥 От халепа! Перебір — у тебе понад 21. |
| BJ_DRAW | 🤝 Нічия. Ставку повернуто. |
| Свет | ⚡ Одеса · 3.1 — за графіком світло вимкнуть о 18:00. |
| Нет данных | ⚪ Поки що немає підтвердженого графіка. |
| Ошибка прав | Лише власник групи може змінити це налаштування. |

## Файлы для разбора

Числа обозначают вхождения, включая повторы.

- app/services/electricity.py — 57
- app/texts/home.py — 55
- app/services/games/blackjack/table_handlers.py — 53
- app/bot/keyboards/inline.py — 38
- app/bot/keyboards/labels.py — 34
- app/texts/cat.py — 31
- app/bot/handlers_core.py — 30
- app/services/electricity_menu.py — 28
- app/services/games/blackjack/views.py — 28
- app/bot/handlers/reply_keyboards.py — 28
- main.py — 28
- app/services/awards/wording.py — 26
- app/services/feedback/handler.py — 26
- app/texts/blackjack.py — 25
- app/services/birthdays/handler.py — 23
- app/services/electricity_catalog.py — 22
- app/services/health.py — 22
- app/services/weather/handler.py — 22
- app/services/admin/handler.py — 20
- app/services/reminders/handler.py — 17
- app/texts/cactus.py — 15
- app/services/awards/views.py — 15
- app/services/games/duel.py — 15
- app/services/games/roulette/service.py — 14
- app/services/translator/handler.py — 13
- app/services/games/blackjack/service.py — 13
- app/db/repositories/electricity.py — 13
- app/texts/translator.py — 12
- app/services/donate/handler.py — 12
- app/services/feedback/export.py — 12
- app/diagnostics.py — 11
- app/services/games/cat_service.py — 11
- app/services/power_report.py — 10
- app/services/games/cactus_service.py — 9
- app/services/games/blackjack/table.py — 9
- app/bot/keyboards/reply.py — 9
- app/scheduler/broadcasts.py — 8
- app/services/games/blackjack/handlers.py — 8
- app/services/games/common.py — 7
- app/services/games/blackjack/loans.py — 7
- app/services/electricity_alerts.py — 6
- app/services/reactions/handler.py — 6
- app/services/games/roulette/views.py — 6
- app/texts/roulette.py — 5
- app/services/kolybude.py — 4
- app/texts/core.py — 4
- app/services/games/blackjack/accounts.py — 4
- app/services/electricity_locations.py — 3
- app/services/awards/handler.py — 3
- app/services/games/duel_service.py — 3
- app/services/games/home.py — 3
- app/services/games/home_service.py — 3
- app/services/games/blackjack/table_store.py — 3
- app/texts/help.py — 2
- app/bot/error_handler.py — 1
- app/bot/middleware.py — 1
- app/scheduler/reminders.py — 1
- app/texts/games.py — 1
- app/services/games/roulette/engine.py — 1
- app/services/games/roulette/handlers.py — 1
- app/db/repositories/chats.py — 1
