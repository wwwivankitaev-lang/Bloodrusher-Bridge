from __future__ import annotations

import shlex


def register_database_tools(mcp, run_ssh):
    """Read-only PostgreSQL inspection through the configured Docker container."""

    @mcp.tool()
    def postgres_read_query(query: str, container: str = "bloodrusher-postgres") -> str:
        """Выполняет только один read-only SQL SELECT/SHOW запрос в PostgreSQL через Docker. Изменения данных и схемы запрещены."""
        if not query or len(query) > 8000 or "\x00" in query:
            raise ValueError("SQL-запрос пуст или превышает 8000 символов.")
        sql = query.strip().rstrip(";").strip()
        upper = sql.upper()
        if not (upper.startswith("SELECT ") or upper.startswith("SELECT\n") or upper.startswith("SHOW ")):
            raise ValueError("Разрешены только SELECT и SHOW.")
        if ";" in sql or "--" in sql or "/*" in sql or "*/" in sql:
            raise ValueError("Несколько SQL-команд и комментарии запрещены.")
        forbidden = (
            "PG_", "DBLINK", "LO_", "NEXTVAL(", "SETVAL(", "SET_CONFIG(",
            "FOR UPDATE", "FOR SHARE", "INTO OUTFILE", "COPY ",
        )
        if any(token in upper for token in forbidden):
            raise ValueError("Запрос содержит запрещённую функцию или конструкцию.")
        if upper.startswith("SELECT") and "(" in sql:
            raise ValueError("В read-only SQL-инструменте вызовы функций отключены; используйте прямые запросы к таблицам.")
        if not container or len(container) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in container):
            raise ValueError("Недопустимое имя Docker-контейнера.")
        command = (
            f"docker exec {shlex.quote(container)} psql -X -v ON_ERROR_STOP=1 "
            "-U bloodrusher -d bloodrusher -P pager=off -P footer=on "
            f"-c {shlex.quote('BEGIN READ ONLY; ' + sql + '; ROLLBACK;')}"
        )
        return run_ssh(command, timeout=30)[:16000]

    @mcp.tool()
    def postgres_schema_overview(container: str = "bloodrusher-postgres") -> str:
        """Показывает таблицы, представления и размеры в базе bloodrusher; только чтение."""
        if not container or len(container) > 128 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in container):
            raise ValueError("Недопустимое имя Docker-контейнера.")
        sql = (
            "SELECT schemaname, tablename, tableowner FROM pg_tables "
            "WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY schemaname, tablename"
        )
        command = (
            f"docker exec {shlex.quote(container)} psql -X -v ON_ERROR_STOP=1 "
            "-U bloodrusher -d bloodrusher -P pager=off "
            f"-c {shlex.quote(sql)}"
        )
        return run_ssh(command, timeout=30)[:16000]
