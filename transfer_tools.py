from __future__ import annotations

import base64
import hashlib
import posixpath
import shlex
import time
import uuid
from pathlib import PurePosixPath


def register_transfer_tools(mcp, ssh_client_factory, project_path_getter):
    """Register bounded SFTP transfer tools rooted at the configured project directory."""

    def clean_relative(value: str) -> str:
        if not value or "\x00" in value:
            raise ValueError("Укажите относительный путь внутри каталога проекта.")
        path = PurePosixPath(value.replace("\\", "/"))
        if path.is_absolute() or any(part in ("..", "") for part in path.parts):
            raise ValueError("Путь должен оставаться внутри каталога проекта.")
        if any(part in (".git", ".env", ".db_password", "secrets", "__pycache__") for part in path.parts):
            raise ValueError("Путь зарезервирован или может содержать секреты.")
        return str(path)

    def checked_remote_path(sftp, base: str, relative: str, allow_missing: bool):
        root = posixpath.normpath(base)
        candidate = posixpath.normpath(posixpath.join(root, relative))
        real_root = sftp.normalize(root)
        parent = posixpath.dirname(candidate)
        real_parent = sftp.normalize(parent) if parent != root else real_root
        if posixpath.commonpath([real_root, real_parent]) != real_root:
            raise ValueError("Путь через символическую ссылку выходит за пределы проекта.")
        try:
            attrs = sftp.lstat(candidate)
            if attrs.st_mode & 0o170000 == 0o120000:
                raise ValueError("Операции с символическими ссылками запрещены.")
            if not allow_missing and not (attrs.st_mode & 0o170000 == 0o100000):
                raise ValueError("Указанный путь не является обычным файлом.")
        except FileNotFoundError:
            if not allow_missing:
                raise
        return candidate

    @mcp.tool()
    def upload_project_file(relative_path: str, content_base64: str) -> str:
        """Загружает текстовый или бинарный файл в каталог проекта по SFTP. Существующий файл сохраняется в резервную копию перед заменой. Не использовать для секретов."""
        rel = clean_relative(relative_path)
        try:
            data = base64.b64decode(content_base64, validate=True)
        except Exception as exc:
            raise ValueError("content_base64 должен содержать корректный Base64.") from exc
        if len(data) > 20 * 1024 * 1024:
            raise ValueError("Максимальный размер файла — 20 МБ.")
        client = ssh_client_factory()
        try:
            sftp = client.open_sftp()
            temp = None
            backup_path = None
            target = None
            try:
                base = posixpath.normpath(project_path_getter())
                target = posixpath.normpath(posixpath.join(base, rel))
                parent = posixpath.dirname(target)
                current = base
                for part in PurePosixPath(posixpath.relpath(parent, base)).parts:
                    if part == ".":
                        continue
                    current = posixpath.join(current, part)
                    try:
                        attrs = sftp.lstat(current)
                        if attrs.st_mode & 0o170000 == 0o120000 or not (attrs.st_mode & 0o040000):
                            raise ValueError("Путь содержит ссылку или не-каталог.")
                    except FileNotFoundError:
                        sftp.mkdir(current, 0o750)
                target = checked_remote_path(sftp, base, rel, True)
                real_base = sftp.normalize(base)
                real_parent = sftp.normalize(parent)
                if posixpath.commonpath([real_base, real_parent]) != real_base:
                    raise ValueError("Путь выходит за пределы проекта.")
                temp = posixpath.join(real_parent, ".bridge-upload-" + uuid.uuid4().hex)
                with sftp.file(temp, "xb") as stream:
                    stream.write(data)
                    stream.flush()
                sftp.chmod(temp, 0o640)

                try:
                    attrs = sftp.lstat(target)
                    if attrs.st_mode & 0o170000 == 0o120000 or not (attrs.st_mode & 0o100000):
                        raise ValueError("Целевой путь не является обычным файлом.")
                    backup_dir = posixpath.join(real_base, ".bridge-backups")
                    try:
                        backup_attrs = sftp.lstat(backup_dir)
                        if backup_attrs.st_mode & 0o170000 == 0o120000 or not (backup_attrs.st_mode & 0o040000):
                            raise ValueError("Каталог резервных копий является ссылкой или не каталогом.")
                    except FileNotFoundError:
                        sftp.mkdir(backup_dir, 0o700)
                    real_backup = sftp.normalize(backup_dir)
                    if posixpath.commonpath([real_base, real_backup]) != real_base:
                        raise ValueError("Каталог резервных копий выходит за пределы проекта.")
                    backup_name = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + "-" + posixpath.basename(target) + ".bak"
                    backup_path = posixpath.join(real_backup, backup_name)
                    sftp.rename(target, backup_path)
                except FileNotFoundError:
                    backup_path = None

                try:
                    try:
                        sftp.posix_rename(temp, target)
                    except (AttributeError, OSError):
                        sftp.rename(temp, target)
                    temp = None
                except Exception:
                    if backup_path:
                        try:
                            sftp.rename(backup_path, target)
                            backup_path = None
                        except Exception:
                            pass
                    raise
                return f"Файл загружен: {rel}; размер: {len(data)} байт; SHA-256: {hashlib.sha256(data).hexdigest()}"
            finally:
                if temp:
                    try:
                        sftp.remove(temp)
                    except Exception:
                        pass
                sftp.close()
        finally:
            client.close()

    @mcp.tool()
    def download_project_file_chunk(relative_path: str, offset: int = 0, length: int = 1024 * 1024) -> str:
        """Скачивает часть большого файла по SFTP. length ограничен 1 МБ; повторяй с offset для последовательной передачи."""
        rel = clean_relative(relative_path)
        if offset < 0 or not 1 <= length <= 1024 * 1024:
            raise ValueError("offset должен быть >= 0, length — от 1 байта до 1 МБ.")
        client = ssh_client_factory()
        try:
            sftp = client.open_sftp()
            try:
                base = posixpath.normpath(project_path_getter())
                target = checked_remote_path(sftp, base, rel, False)
                real_target = sftp.normalize(target)
                if posixpath.commonpath([sftp.normalize(base), real_target]) != sftp.normalize(base):
                    raise ValueError("Путь выходит за пределы проекта.")
                attrs = sftp.stat(target)
                if not (attrs.st_mode & 0o170000 == 0o100000):
                    raise ValueError("Разрешено скачивать только обычные файлы.")
                with sftp.file(target, "rb") as stream:
                    stream.seek(offset)
                    data = stream.read(length)
                return (f"FILE {rel}\\nSIZE {attrs.st_size}\\nOFFSET {offset}\\n"
                        f"READ {len(data)}\\nEOF {str(offset + len(data) >= attrs.st_size).lower()}\\n"
                        f"BASE64\\n{base64.b64encode(data).decode('ascii')}")
            finally:
                sftp.close()
        finally:
            client.close()

    @mcp.tool()
    def download_project_file(relative_path: str) -> str:
        """Скачивает файл из каталога проекта и возвращает его содержимое в Base64. Секретные пути запрещены."""
        rel = clean_relative(relative_path)
        client = ssh_client_factory()
        try:
            sftp = client.open_sftp()
            try:
                base = posixpath.normpath(project_path_getter())
                target = checked_remote_path(sftp, base, rel, False)
                real_target = sftp.normalize(target)
                if posixpath.commonpath([sftp.normalize(base), real_target]) != sftp.normalize(base):
                    raise ValueError("Путь выходит за пределы проекта.")
                with sftp.file(target, "rb") as stream:
                    data = stream.read(2 * 1024 * 1024 + 1)
                if len(data) > 2 * 1024 * 1024:
                    raise ValueError("Файл превышает лимит скачивания 2 МБ. Для больших файлов используй архивную передачу или отдельный локальный канал.")
                return f"FILE {rel}\nSIZE {len(data)}\nSHA256 {hashlib.sha256(data).hexdigest()}\nBASE64\n{base64.b64encode(data).decode('ascii')}"
            finally:
                sftp.close()
        finally:
            client.close()
