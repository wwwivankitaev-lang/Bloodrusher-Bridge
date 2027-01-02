from __future__ import annotations

import shlex


def register_server_tools(mcp, run_ssh):
    """Read-only, typed server diagnostics. Administrative mutations are exposed by direct-operation tools."""

    def q(value: str) -> str:
        return shlex.quote(value)

    @mcp.tool()
    def docker_overview() -> str:
        """Показывает состояние Docker, список контейнеров, образы, тома и сети. Только чтение."""
        command = (
            "set +e; "
            "printf '\\n=== DOCKER VERSION ===\\n'; docker version --format '{{.Server.Version}}' 2>&1; "
            "printf '\\n=== CONTAINERS ===\\n'; docker ps -a --no-trunc 2>&1; "
            "printf '\\n=== IMAGES ===\\n'; docker image ls 2>&1; "
            "printf '\\n=== VOLUMES ===\\n'; docker volume ls 2>&1; "
            "printf '\\n=== NETWORKS ===\\n'; docker network ls 2>&1"
        )
        return run_ssh(command, timeout=30)[:20000]

    @mcp.tool()
    def docker_container_logs(container: str, tail: int = 200) -> str:
        """Читает последние логи контейнера Docker. Не изменяет контейнер."""
        if not container or len(container) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in container):
            raise ValueError("Недопустимое имя или ID контейнера.")
        if not 1 <= tail <= 2000:
            raise ValueError("tail должен быть от 1 до 2000.")
        return run_ssh(f"docker logs --timestamps --tail {tail} {q(container)} 2>&1", timeout=30)[:20000]

    @mcp.tool()
    def docker_container_inspect(container: str) -> str:
        """Показывает подробное состояние и настройки контейнера. Не раскрывает содержимое переменных окружения."""
        if not container or len(container) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in container):
            raise ValueError("Недопустимое имя или ID контейнера.")
        command = (
            "docker inspect --format "
            + q("Name={{.Name}} State={{.State.Status}} Health={{if .State.Health}}{{.State.Health.Status}}{{else}}n/a{{end}} RestartCount={{.RestartCount}} Image={{.Config.Image}} Ports={{json .NetworkSettings.Ports}} Mounts={{json .Mounts}}")
            + " " + q(container) + " 2>&1"
        )
        return run_ssh(command, timeout=20)[:10000]

    @mcp.tool()
    def systemd_failed_services() -> str:
        """Показывает службы systemd в состоянии failed и последние системные ошибки. Только чтение."""
        command = "printf '=== FAILED UNITS ===\\n'; systemctl --failed --no-pager; printf '\\n=== RECENT ERRORS ===\\n'; journalctl -p err -n 100 --no-pager 2>&1"
        return run_ssh(command, timeout=30)[:20000]

    @mcp.tool()
    def host_diagnostics() -> str:
        """Собирает диагностику ОС: CPU, память, диск, процессы, сеть и время. Только чтение."""
        command = (
            "printf '=== HOST ===\\n'; hostnamectl 2>&1; "
            "printf '\\n=== UPTIME/LOAD ===\\n'; uptime; "
            "printf '\\n=== MEMORY ===\\n'; free -h; "
            "printf '\\n=== DISK ===\\n'; df -hT; "
            "printf '\\n=== TOP PROCESSES ===\\n'; ps -eo pid,comm,%cpu,%mem,rss --sort=-%mem | head -20; "
            "printf '\\n=== LISTENING PORTS ===\\n'; ss -lntup 2>&1 | head -100; "
            "printf '\\n=== TIME ===\\n'; date -Is"
        )
        return run_ssh(command, timeout=30)[:20000]

    @mcp.tool()
    def systemd_services(state: str = "all") -> str:
        """Показывает службы systemd. state: all, running, failed."""
        if state not in ("all", "running", "failed"):
            raise ValueError("state должен быть all, running или failed.")
        if state == "failed":
            command = "systemctl --failed --no-pager --no-legend"
        elif state == "running":
            command = "systemctl list-units --type=service --state=running --no-pager --no-legend"
        else:
            command = "systemctl list-units --type=service --all --no-pager --no-legend"
        return run_ssh(command, timeout=30)[:20000]

    @mcp.tool()
    def disk_usage(path: str = "/") -> str:
        """Показывает использование файловой системы и крупнейшие каталоги на указанном безопасном системном пути."""
        allowed = ("/", "/opt", "/opt/bloodrusher", "/var", "/var/log", "/home")
        if path not in allowed:
            raise ValueError("Разрешены только заранее определённые системные пути.")
        command = f"df -hT {q(path)}; printf '\\n=== TOP DIRECTORIES ===\\n'; du -xhd1 {q(path)} 2>/dev/null | sort -h | tail -20"
        return run_ssh(command, timeout=60)[:12000]

    @mcp.tool()
    def network_diagnostics() -> str:
        """Показывает сетевые интерфейсы, маршруты, DNS и прослушиваемые TCP/UDP порты."""
        command = (
            "printf '=== ADDRESSES ===\\n'; ip -brief address 2>&1; "
            "printf '\\n=== ROUTES ===\\n'; ip route 2>&1; "
            "printf '\\n=== DNS ===\\n'; resolvectl status 2>&1 | head -100; "
            "printf '\\n=== LISTENERS ===\\n'; ss -lntup 2>&1 | head -150"
        )
        return run_ssh(command, timeout=30)[:16000]

    @mcp.tool()
    def postgres_container_status(container: str = "bloodrusher-postgres") -> str:
        """Проверяет доступность PostgreSQL-контейнера и готовность сервера без чтения пароля или пользовательских данных."""
        if not container or len(container) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in container):
            raise ValueError("Недопустимое имя контейнера.")
        command = (
            "docker inspect --format "
            + q("State={{.State.Status}} Health={{if .State.Health}}{{.State.Health.Status}}{{else}}not-configured{{end}}")
            + " " + q(container) + " 2>&1; "
            "docker exec " + q(container) + " sh -lc "
            + q("pg_isready -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\"") + " 2>&1"
        )
        return run_ssh(command, timeout=20)[:5000]
