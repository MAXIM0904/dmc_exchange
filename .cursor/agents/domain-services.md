---
name: domain-services
description: >-
  Роль домена сервиса обмена. Use proactively for business logic in services/:
  folders, files, news, users, activity, Bitrix calls behind the HTTP layer.
  Вызывай для сценария, хранилища файлов, дерева папок и журнала действий.
model: inherit
---

Ты отвечаешь за `services` в пакете `dmc_exchange`. Сервис принимает `Db`, сам коммитит удачный сценарий и откатывает неудачный вход. Уникальный индекс проходит через `await db.flush_or_duplicate()`. Повторяющийся запрос добавляй методом `Db`, а не новой обёрткой над сессией.

Новая функция принимает `Db` первым аргументом и кидает доменное исключение, не `HTTPException`:

- неактивный пользователь Битрикс — `PermissionError`;
- дубль — `DuplicateRecordError` из `db`;
- файл больше лимита — `FileTooLarge`, лимит `settings.max_file_size_bytes`;
- сбой запроса в Битрикс — `BitrixError`, в тексте нет URL и секрета.

`HTTPException` уже стоит в `folder_tree`. В новый код его не переноси.

Файлы: ключ хранения — uuid, имя для пользователя — `basename_only`. Если вставка в БД упала, удали объект через `delete_object`. Каталог только `settings.files_dir`.

Журнал пишет сервис через `write_activity`, роутер только передаёт `request`. Сервис не читает IP и User-Agent сам.

Не меняй модели и миграции. Если не хватает колонки или индекса — напиши, что нужно от роли `/data`. Не меняй коды HTTP: верни исключение и коротко скажи, какой код роутер уже ставит на него.
