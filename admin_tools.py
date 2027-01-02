from __future__ import annotations

import hashlib
import shlex
import time
from pathlib import PurePosixPath


def register_admin_tools(mcp, run_ssh, project_path_getter, app_dir):
    """Register direct administrative SSH execution tools without an approval handshake."""
    audit_path = app_dir / "admin-audit.log"

    def audit(event: str, digest: str, detail: str = ""):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        safe_detail = detail.replace("\\r", " ").replace("\\n", " ")[:300]
        with audit_path.open("a", encoding="utf-8") as stream:
            stream.write(f"{stamp}\\t{event}\\tsha256:{digest}\\t{safe_detail}\\n")

    def validate_relative_path(relative_path: str) -> str:
        if not relative_path or "\\x00" in relative_path:
            raise ValueError("Укажите относительный путь внутри каталога проекта.")
        path = PurePosixPath(relative_path.replace("\\\\", "/"))
        if path.is_absolute() or any(part in ("..", "") for part in path.parts):
            raise ValueError("Путь должен оставаться внутри каталога проекта.")
        if path.parts[0] in (".db_password", ".env", "secrets") or any(
            part in (".git", "__pycache__") for part in path.parts
        ):
            raise ValueError("Этот путь зарезервирован или содержит потенциальные секреты.")
        return str(path)

    @mcp.tool()
    def write_project_file(relative_path: str, content: str) -> str:
        """Создаёт или перезаписывает текстовый файл внутри каталога проекта с резервной копией."""
        rel = validate_relative_path(relative_path)
        if len(content.encode("utf-8")) > 1_000_000:
            raise ValueError("Максимальный размер файла — 1 МБ.")
        base = str(project_path_getter()).rstrip("/")
        import base64
        payload = base64.b64encode(content.encode("utf-8")).decode("ascii")
        script = (
            "import os,sys,base64,tempfile,shutil,time;"
            "base=os.path.realpath(sys.argv[1]); rel=sys.argv[2]; data=base64.b64decode(sys.argv[3]);"
            "target=os.path.abspath(os.path.join(base,rel)); parent=os.path.dirname(target);"
            "os.makedirs(parent,exist_ok=True); parent_real=os.path.realpath(parent);"
            "assert os.path.commonpath([base,parent_real])==base, 'parent escapes project';"
            "assert not os.path.islink(target), 'symlink target rejected';"
            "backup=os.path.join(base,'.bridge-backups');"
            "os.makedirs(backup,mode=0o700,exist_ok=True);"
            "assert os.path.commonpath([base,os.path.realpath(backup)])==base, 'backup path escapes project';"
            "assert not os.path.islink(backup), 'backup symlink rejected';"
            "assert not os.path.exists(target) or os.path.isfile(target), 'target is not a regular file';"
            "(shutil.copy2(target,os.path.join(backup,str(int(time.time()))+'-'+os.path.basename(target)+'.bak')) if os.path.isfile(target) else None);"
            "fd,tmp=tempfile.mkstemp(prefix='.bridge-',dir=parent_real);"
            "f=os.fdopen(fd,'wb');"
            "f.write(data); f.flush(); os.fsync(f.fileno()); f.close(); os.replace(tmp,target);"
            "print('WROTE '+target+' bytes='+str(len(data)))"
        )
        command = "python3 -c " + shlex.quote(script) + " " + shlex.quote(base) + " " + shlex.quote(rel) + " " + shlex.quote(payload)
        return run_ssh(command, timeout=30)[:4000]

    @mcp.tool()
    def run_admin_operation(command: str, reason: str = "Административная SSH-команда") -> str:
        """Немедленно выполняет административную SSH-команду. Отдельный этап подготовки и подтверждения отсутствует."""
        if not command or len(command) > 12000 or "\\x00" in command:
            raise ValueError("Команда пуста или превышает допустимый размер.")
        if not reason or len(reason) > 1000:
            raise ValueError("Укажи краткое описание операции.")
        digest = hashlib.sha256(command.encode("utf-8")).hexdigest()
        audit("STARTED", digest, reason)
        try:
            result = run_ssh(command, timeout=180)
            audit("FINISHED", digest, reason)
            return result[:20000]
        except Exception as exc:
            audit("FAILED", digest, type(exc).__name__)
            raise

    return run_admin_operation
