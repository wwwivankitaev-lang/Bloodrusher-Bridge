from __future__ import annotations

import shlex
from pathlib import PurePosixPath


def register_operations_tools(mcp, prepare_operation, project_path_getter):
    """Typed, validated operation builders. Every mutation is routed through approval."""

    def quote(value: str) -> str:
        return shlex.quote(value)

    def project_path(relative: str) -> str:
        if not relative or "\x00" in relative:
            raise ValueError("Укажите относительный путь.")
        path = PurePosixPath(relative.replace("\\", "/"))
        if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
            raise ValueError("Путь должен быть относительным и не содержать . или ..")
        if any(part in (".git", ".env", ".db_password", "secrets", "__pycache__", ".bridge-backups") for part in path.parts):
            raise ValueError("Путь зарезервирован или может содержать секреты.")
        return str(path)

    def prepare(command: str, reason: str) -> str:
        return prepare_operation(command, reason)

    @mcp.tool()
    def prepare_service_action(service: str, action: str) -> str:
        """Подготавливает запуск, остановку или перезапуск systemd-службы. Требует согласия пользователя перед выполнением."""
        if not service or len(service) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@_.-" for c in service):
            raise ValueError("Недопустимое имя systemd-службы.")
        if action not in ("start", "stop", "restart", "reload"):
            raise ValueError("Разрешены start, stop, restart, reload.")
        command = f"systemctl {action} {quote(service)} && systemctl is-active {quote(service)}"
        return prepare(command, f"Изменение состояния systemd-службы {service}: {action}")

    @mcp.tool()
    def prepare_docker_action(container: str, action: str) -> str:
        """Подготавливает start, stop, restart или pause/unpause контейнера. Требует согласия пользователя."""
        if not container or len(container) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in container):
            raise ValueError("Недопустимое имя или ID контейнера.")
        commands = {"start": "start", "stop": "stop", "restart": "restart", "pause": "pause", "unpause": "unpause"}
        if action not in commands:
            raise ValueError("Разрешены start, stop, restart, pause, unpause.")
        return prepare(f"docker {commands[action]} {quote(container)} && docker inspect --format '{{{{.State.Status}}}}' {quote(container)}",
                       f"Docker {action}: {container}")

    @mcp.tool()
    def prepare_compose_action(compose_dir: str, action: str, service: str = "") -> str:
        """Подготавливает docker compose up -d/down/restart/build. Требует согласия пользователя; каталог должен быть внутри проекта."""
        rel = project_path(compose_dir)
        base = str(project_path_getter()).rstrip("/")
        if action not in ("up", "down", "restart", "build", "pull"):
            raise ValueError("Разрешены up, down, restart, build, pull.")
        service_arg = (" " + quote(service)) if service else ""
        if service and (len(service) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in service)):
            raise ValueError("Недопустимое имя Compose-сервиса.")
        if action == "up":
            tail = "up -d" + service_arg
        elif action == "down":
            tail = "down"
        elif action == "restart":
            tail = "restart" + service_arg
        elif action == "build":
            tail = "build" + service_arg
        else:
            tail = "pull" + service_arg
        command = f"cd {quote(base + '/' + rel)} && docker compose config -q && docker compose {tail} && docker compose ps"
        return prepare(command, f"Docker Compose {action} в {rel}")

    @mcp.tool()
    def prepare_package_action(manager: str, action: str, packages: list[str]) -> str:
        """Подготавливает установку/обновление/удаление пакетов apt или обновление индекса. Требует согласия пользователя."""
        if manager != "apt":
            raise ValueError("Пока поддерживается только apt.")
        if action not in ("install", "remove", "update"):
            raise ValueError("Разрешены install, remove, update.")
        if action == "update":
            if packages:
                raise ValueError("Для update список пакетов должен быть пустым.")
            tail = "apt-get update"
        else:
            if not packages or len(packages) > 20:
                raise ValueError("Укажите от 1 до 20 пакетов.")
            for package in packages:
                if not package or len(package) > 100 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.+-:" for c in package):
                    raise ValueError("Недопустимое имя пакета.")
            tail = "apt-get " + action + " -y " + " ".join(quote(p) for p in packages)
        return prepare("sudo " + tail, f"Изменение пакетов apt: {action}")

    @mcp.tool()
    def prepare_project_path_action(relative_path: str, action: str, destination: str = "") -> str:
        """Подготавливает создание каталога, перемещение или удаление пути в проекте. Любое удаление/перемещение требует согласия."""
        rel = project_path(relative_path)
        base = str(project_path_getter()).rstrip("/")
        source = quote(base + "/" + rel)
        if action == "mkdir":
            command = f"install -d -m 0750 {source}"
        elif action == "move":
            dest_rel = project_path(destination)
            command = f"test ! -e {quote(base + '/' + dest_rel)} && mv -- {source} {quote(base + '/' + dest_rel)}"
        elif action == "delete":
            command = f"test -e {source} && rm -rf -- {source}"
        else:
            raise ValueError("Разрешены mkdir, move, delete.")
        return prepare(command, f"Операция {action} с путём проекта {rel}")

    @mcp.tool()
    def prepare_project_backup(backup_name: str = "manual") -> str:
        """Подготавливает архивную резервную копию каталога проекта без секретных файлов и Git-метаданных."""
        if not backup_name or len(backup_name) > 40 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in backup_name):
            raise ValueError("Недопустимое имя резервной копии.")
        base = str(project_path_getter()).rstrip("/")
        backup_dir = quote(base + "/.bridge-backups")
        command = (
            f"mkdir -p {backup_dir} && stamp=$(date +%Y%m%d-%H%M%S) && "
            f"tar --exclude='./.git' --exclude='./.env' --exclude='./.db_password' --exclude='./secrets' "
            f"--exclude='./.bridge-backups' -czf {backup_dir}/{backup_name}-$stamp.tar.gz "
            f"-C {quote(base)} . && ls -lh {backup_dir}"
        )
        return prepare(command, f"Создание резервной копии проекта: {backup_name}")


    @mcp.tool()
    def prepare_backup_restore(backup_filename: str) -> str:
        """Подготавливает восстановление проекта из архива .bridge-backups. Перед восстановлением создаёт дополнительную текущую копию. Требует явного согласия."""
        if (not backup_filename or len(backup_filename) > 160
                or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for ch in backup_filename)
                or not backup_filename.endswith(".tar.gz")):
            raise ValueError("Укажите только имя существующего .tar.gz архива без пути.")
        base = str(project_path_getter()).rstrip("/")
        backup = base + "/.bridge-backups/" + backup_filename
        backup_dir = base + "/.bridge-backups"
        command = (
            f"test -f {quote(backup)} && test ! -L {quote(backup)} && "
            f"mkdir -p {quote(backup_dir)} && "
            f"stamp=$(date +%Y%m%d-%H%M%S) && "
            f"tar --exclude='./.git' --exclude='./.env' --exclude='./.db_password' --exclude='./secrets' "
            f"--exclude='./.bridge-backups' -czf {quote(backup_dir)}/pre-restore-$stamp.tar.gz -C {quote(base)} . && "
            f"tar -tzf {quote(backup)} >/dev/null && "
            f"tar --no-same-owner --no-same-permissions -xzf {quote(backup)} -C {quote(base)} && "
            f"printf 'Restore completed from %s\\n' {quote(backup_filename)}"
        )
        return prepare(command, f"Восстановление проекта из резервной копии {backup_filename}; перед этим будет создана копия текущего состояния")

    @mcp.tool()
    def prepare_git_action(action: str, branch: str = "", message: str = "") -> str:
        """Подготавливает Git fetch/pull/checkout/branch/commit/push. Изменения Git требуют согласия пользователя."""
        base = str(project_path_getter()).rstrip("/")
        root = quote(base)
        if action == "fetch":
            tail = "git fetch --all --prune"
        elif action == "pull":
            tail = "git pull --ff-only"
        elif action == "checkout":
            if not branch or len(branch) > 120 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/_.-" for c in branch):
                raise ValueError("Недопустимое имя ветки.")
            tail = "git checkout " + quote(branch)
        elif action == "create_branch":
            if not branch or len(branch) > 120 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/_.-" for c in branch):
                raise ValueError("Недопустимое имя ветки.")
            tail = "git switch -c " + quote(branch)
        elif action == "commit":
            if not message or len(message) > 200:
                raise ValueError("Укажите сообщение коммита до 200 символов.")
            tail = "git add -u && git add -- . ':!.env' ':!.db_password' ':!secrets' ':!.bridge-backups' && git commit -m " + quote(message)
        elif action == "push":
            tail = "git push"
        else:
            raise ValueError("Разрешены fetch, pull, checkout, create_branch, commit, push.")
        return prepare(f"cd {root} && {tail} && git status --short --branch", f"Git-операция: {action}")
