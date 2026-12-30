from __future__ import annotations

import shlex


def register_git_tools(mcp, run_ssh, project_path_getter):
    """Read-only Git and project environment inspection tools."""

    def project_command(args: str) -> str:
        root = shlex.quote(str(project_path_getter()))
        return f"if [ -d {root} ]; then cd {root} && {args}; else echo 'Project directory not found'; exit 2; fi"

    @mcp.tool()
    def project_git_status() -> str:
        """Показывает Git-ветку, изменённые файлы и состояние рабочего дерева проекта. Только чтение."""
        command = project_command("git status --short --branch 2>&1; printf '\\n=== REMOTE ===\\n'; git remote -v 2>&1 | sed -E 's#(https?://)[^/@]+:[^/@]+@#\\1[credentials-redacted]@#g'")
        return run_ssh(command, timeout=20)[:10000]

    @mcp.tool()
    def project_git_recent_commits(count: int = 12) -> str:
        """Показывает последние коммиты проекта. Только чтение."""
        if not 1 <= count <= 50:
            raise ValueError("count должен быть от 1 до 50.")
        return run_ssh(project_command(f"git log -n {count} --date=iso-strict --pretty=format:'%h %ad %an %s' 2>&1"), timeout=20)[:10000]

    @mcp.tool()
    def project_git_diff_summary() -> str:
        """Показывает сводку незакоммиченных изменений проекта без раскрытия содержимого секретных файлов."""
        command = project_command("git diff --stat; printf '\\n=== UNTRACKED ===\\n'; git ls-files --others --exclude-standard | head -200")
        return run_ssh(command, timeout=20)[:10000]

    @mcp.tool()
    def project_search(query: str, max_results: int = 100) -> str:
        """Ищет текст в исходниках проекта, исключая Git, секреты, резервные копии и бинарные файлы."""
        if not query or len(query) > 300 or "\\x00" in query:
            raise ValueError("Поисковый запрос пуст или слишком длинный.")
        if not 1 <= max_results <= 300:
            raise ValueError("max_results должен быть от 1 до 300.")
        pattern = shlex.quote(query)
        command = project_command(
            "if command -v rg >/dev/null 2>&1; then "
            f"rg -n --hidden --glob '!\.git/**' --glob '!\.env' --glob '!\.db_password' "
            f"--glob '!secrets/**' --glob '!.bridge-backups/**' --glob '!__pycache__/**' "
            f"--max-count 5 {pattern} . | head -n {max_results}; "
            "else grep -RIn --exclude-dir=.git --exclude-dir=.bridge-backups "
            f"--exclude=.env --exclude=.db_password {pattern} . 2>/dev/null | head -n {max_results}; fi"
        )
        return run_ssh(command, timeout=30)[:20000]

    @mcp.tool()
    def project_backup_list() -> str:
        """Показывает список архивов резервных копий проекта и их размеры. Не читает содержимое архивов."""
        base = shlex.quote(str(project_path_getter()).rstrip("/") + "/.bridge-backups")
        command = f"if [ -d {base} ] && [ ! -L {base} ]; then find {base} -maxdepth 1 -type f -name '*.tar.gz' -printf '%f\\t%s bytes\\n' | sort; else echo 'Backup directory not found'; fi"
        return run_ssh(command, timeout=20)[:10000]

    @mcp.tool()
    def project_runtime_inventory() -> str:
        """Проверяет доступность Python, Git, Docker Compose, curl и основных системных утилит. Только чтение."""
        command = (
            "printf '=== TOOLS ===\\n'; "
            "for tool in python3 git docker curl tar gzip systemctl journalctl; do "
            "if command -v \"$tool\" >/dev/null 2>&1; then printf '%s: ' \"$tool\"; command -v \"$tool\"; "
            "else printf '%s: MISSING\\n' \"$tool\"; fi; done; "
            "printf '\\n=== DOCKER COMPOSE ===\\n'; docker compose version 2>&1; "
            "printf '\\n=== PYTHON ===\\n'; python3 --version 2>&1"
        )
        return run_ssh(command, timeout=20)[:10000]
