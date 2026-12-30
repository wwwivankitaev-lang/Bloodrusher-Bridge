from __future__ import annotations

import shlex
from urllib.parse import urlsplit


def register_dev_tools(mcp, run_ssh, project_path_getter):
    """Bounded project inspection, build/test and HTTP smoke-check tools."""

    def root():
        return shlex.quote(str(project_path_getter()).rstrip("/"))

    @mcp.tool()
    def project_tree(max_depth: int = 4, max_entries: int = 300) -> str:
        """Показывает дерево проекта. Скрывает Git, секреты, виртуальные окружения и резервные копии."""
        if not 1 <= max_depth <= 8 or not 1 <= max_entries <= 1000:
            raise ValueError("max_depth: 1..8; max_entries: 1..1000.")
        r = root()
        cmd = (
            f"cd {r} && find . -maxdepth {max_depth} "
            "-not -path './.git*' -not -path './.bridge-backups*' "
            "-not -path './.venv*' -not -path './venv*' "
            "-not -path './node_modules*' -not -path './__pycache__*' "
            "-not -name '.env' -not -name '.db_password' -not -path './secrets*' "
            f"-print | sort | head -n {max_entries}"
        )
        return run_ssh(cmd, timeout=20)[:20000]

    @mcp.tool()
    def project_manifests() -> str:
        """Определяет тип проекта по стандартным manifest-файлам и показывает найденные файлы."""
        r = root()
        cmd = (
            f"cd {r} && for f in pyproject.toml requirements.txt setup.py "
            "package.json package-lock.json pnpm-lock.yaml yarn.lock "
            "*.sln *.csproj pom.xml build.gradle build.gradle.kts settings.gradle "
            "Cargo.toml go.mod Makefile Dockerfile compose.yaml docker-compose.yml; do "
            "for p in $f; do [ -f \"$p\" ] && printf '%s\\n' \"$p\"; done; done | sort -u"
        )
        return run_ssh(cmd, timeout=20)[:10000]

    @mcp.tool()
    def project_build_or_test(project_type: str, action: str = "test") -> str:
        """Запускает стандартную сборку или тесты проекта. Разрешены python, dotnet, node, maven, gradle, go. Команда ограничена таймаутом."""
        if action not in ("build", "test"):
            raise ValueError("action должен быть build или test.")
        commands = {
            ("python", "test"): "if [ -f pyproject.toml ] || [ -d tests ]; then python3 -m unittest discover -s tests -v; else python3 -m compileall -q .; fi",
            ("python", "build"): "python3 -m compileall -q .",
            ("dotnet", "test"): "dotnet test --no-restore",
            ("dotnet", "build"): "dotnet build --no-restore",
            ("node", "test"): "npm test -- --runInBand",
            ("node", "build"): "npm run build",
            ("maven", "test"): "mvn -B test",
            ("maven", "build"): "mvn -B package -DskipTests",
            ("gradle", "test"): "./gradlew test --no-daemon",
            ("gradle", "build"): "./gradlew build --no-daemon",
            ("go", "test"): "go test ./...",
            ("go", "build"): "go build ./...",
        }
        if project_type not in ("python", "dotnet", "node", "maven", "gradle", "go"):
            raise ValueError("Неподдерживаемый тип проекта.")
        r = root()
        command = f"cd {r} && {commands[(project_type, action)]}"
        return run_ssh(command, timeout=240)[:20000]

    @mcp.tool()
    def http_endpoint_check(url: str, expected_status: int = 200) -> str:
        """Проверяет HTTP(S) endpoint с VPS: статус, заголовки и время ответа. Не отправляет данные и не следует редиректам."""
        if not 100 <= expected_status <= 599:
            raise ValueError("Ожидаемый HTTP статус должен быть от 100 до 599.")
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Укажите полный HTTP(S) URL без логина и пароля.")
        if any(ch in url for ch in ("\\n", "\\r", "\\x00")):
            raise ValueError("URL содержит недопустимые символы.")
        target = shlex.quote(url)
        cmd = (
            "curl --silent --show-error --max-time 15 --connect-timeout 5 "
            "--max-redirs 0 --output /dev/null "
            "--write-out 'http_status=%{http_code}\\nconnect_seconds=%{time_connect}\\ntotal_seconds=%{time_total}\\nremote_ip=%{remote_ip}\\n' "
            f"{target}; rc=$?; printf 'curl_exit=%s\\nexpected_status={expected_status}\\n' \"$rc\"; "
            "test \"$rc\" -eq 0"
        )
        return run_ssh(cmd, timeout=20)[:5000]
