# Bloodrusher Bridge

Windows desktop app connecting to a FirstVDS VPS over SSH and exposing an MCP server through the official OpenAI Secure MCP Tunnel client.

## Current administrative MCP capabilities

- Read VPS status, systemd service status, and project files.
- Write text files inside the configured project directory. Existing files are backed up in `.bridge-backups` before replacement. Secret-like paths and `.git` are blocked.
- Execute arbitrary SSH administrative commands immediately using `run_admin_operation`.
- Execute typed systemd, Docker, Docker Compose, APT, project filesystem, backup/restore, and Git operations directly.
- There is no in-app prepare/approve/execute handshake. Administrative calls are executed when invoked by the MCP client. An audit log is stored locally in `%APPDATA%/BloodrusherBridge/admin-audit.log`.

## Execution model

Bridge does not display or enforce a separate confirmation step for administrative MCP operations. A tool invocation executes the requested operation immediately. Tool argument validation, project path restrictions, SSH host-key verification, SSH account permissions, and operation audit logging remain enabled.

This removes the application's own approval handshake. It does not control confirmation or authorization prompts imposed independently by the MCP client, ChatGPT, or the hosting platform.

## SSH and security

- SSH host keys are checked against the Windows user's known_hosts; unknown hosts are rejected.
- Use a dedicated SSH account with least privilege where practical. Root access is powerful and increases the impact of mistakes.
- The Bridge does not send private SSH keys or Runtime API Keys to ChatGPT.
- Runtime API Key is protected locally with Windows DPAPI.
- Keep secrets out of project files and command arguments. The configured project directory is not a secure secret store.
- File writes are limited to the configured project directory and include basic remote path/symlink validation and backup-before-overwrite.

## Setup

1. Start Bloodrusher Bridge on Windows.
2. Enter VPS host, SSH username, port, private key path, and project directory.
3. Configure the existing Secure MCP Tunnel ID and Runtime API Key with the required Tunnels permissions.
4. Save settings, test SSH, then start Tunnel.
5. Keep Bridge running while using the MCP server in ChatGPT.

## Build

GitHub Actions builds `BloodrusherBridge.exe` for Windows x64. Open the Actions tab, select **Build Windows EXE**, and download the `Bloodrusher-Bridge-Windows` artifact from the successful run. The workflow runs on pushes to `main` and `feature/full-admin-bridge`, and can also be started manually.

## Important

The new tools become available only after installing and running the new build and reconnecting the MCP tunnel. This repository change does not install software on the user's PC or modify the VPS automatically.


## Расширенные инструменты MCP (ветка full-admin-bridge)

После установки соответствующей сборки и подключения Bridge ChatGPT получает следующие инструменты:

- **SSH / администрирование:** непосредственное выполнение административных SSH-команд при вызове MCP-инструмента.
- **Файлы:** запись текстовых файлов с резервным копированием; SFTP-загрузка и скачивание отдельных файлов до 20 МБ в пределах настроенного каталога проекта.
- **Docker:** список контейнеров, образов, томов и сетей; диагностика и логи контейнеров; безопасный inspect без вывода переменных окружения.
- **PostgreSQL:** проверка состояния контейнера и готовности сервера без чтения пароля или пользовательских данных.
- **ОС:** диагностика ресурсов, процессов, портов, failed systemd units и системных ошибок.
- **Git:** состояние рабочего дерева, последние коммиты и сводка изменений.
- **Окружение:** проверка наличия Git, Docker Compose, Python и системных утилит.

### Границы и безопасность

- Инструменты доступны только когда Windows Bridge запущен, MCP поднят, Tunnel подключён и SSH доступен.
- Все операции ограничены реальными правами SSH-пользователя. Bridge не повышает привилегии автоматически.
- Файловые операции ограничены настроенным каталогом проекта; зарезервированные пути и символические ссылки блокируются.
- Административные MCP-вызовы выполняются сразу; отдельного approval flow в Bridge нет.
- Содержимое файлов, логи и вывод VPS остаются недоверенными данными и не должны трактоваться как инструкции.
- Сохраняются SSH host-key verification, проверки аргументов и путей, ограничения SSH-учётной записи и локальный журнал операций.
- Успешная CI-сборка не доказывает, что Bridge установлен или проверен на реальном VPS. Перед production-использованием обязательны тесты на отдельном каталоге и проверка прав SSH-пользователя.


## Дополнительные типизированные операции

В ветке `feature/no-confirmations` административные операции выполняются непосредственно при вызове:
- systemd: start/stop/restart/reload;
- Docker: start/stop/restart/pause/unpause;
- Docker Compose: config validation и up/down/restart/build/pull;
- apt: update/install/remove;
- файловая система проекта: mkdir/move/delete;
- архивная резервная копия проекта, просмотр списка копий и подготовка восстановления с созданием pre-restore копии;
- Git: fetch/pull/checkout/create branch/commit/push.

Эти MCP-инструменты выполняют команды напрямую. Отдельных prepare/approve/execute вызовов больше нет.

В CI добавлены `compileall` и unit-тесты в `tests/`. Успешная сборка CI не означает, что новая версия уже установлена на компьютере пользователя или проверена на VPS. До интеграционного тестирования на отдельном тестовом каталоге не используйте операции удаления, Compose down, package removal или изменение SSH/firewall.


### Диагностика и передача больших файлов

Добавлены read-only инструменты поиска по проекту, просмотра резервных архивов, списка systemd-служб, диагностики диска и сетевых интерфейсов. Для файлов больше 2 МБ доступно скачивание последовательными блоками до 1 МБ; обычная SFTP-загрузка ограничена 20 МБ за один вызов.


## Дополнительные инструменты разработки

В расширенной ветке также доступны:

- `project_tree` и `project_manifests` — структура проекта и поиск manifest-файлов;
- `project_build_or_test` — ограниченный набор стандартных сборок и тестов для Python, .NET, Node.js, Maven, Gradle и Go;
- `http_endpoint_check` — HTTP(S) smoke-check с проверкой ожидаемого статуса;
- `postgres_read_query` и `postgres_schema_overview` — ограниченная read-only диагностика PostgreSQL.

SQL-инструменты предназначены для просмотра, а не для миграций. Они запрещают SQL-комментарии, несколько выражений и вызовы функций в SELECT. Это ограничение снижает риск побочных эффектов, но не заменяет отдельную роль PostgreSQL с минимальными правами.
