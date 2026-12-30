from __future__ import annotations

import json
import os
import socket
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import paramiko
import uvicorn
from mcp.server.fastmcp import FastMCP

APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "BloodrusherBridge"
CONFIG_PATH = APP_DIR / "config.json"
APP_DIR.mkdir(parents=True, exist_ok=True)

config = {
    "host": "",
    "username": "root",
    "key_path": "",
    "port": 22,
    "project_path": "/opt/bloodrusher",
    "bind_host": "127.0.0.1",
    "bind_port": 8765,
}
if CONFIG_PATH.exists():
    try:
        config.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except Exception:
        pass

mcp = FastMCP("Bloodrusher Bridge")
ssh_lock = threading.Lock()


def ssh_client() -> paramiko.SSHClient:
    if not config.get("host") or not config.get("key_path"):
        raise RuntimeError("Укажите адрес VPS и путь к приватному SSH-ключу.")
    key_file = Path(config["key_path"]).expanduser()
    if not key_file.is_file():
        raise RuntimeError("Файл приватного SSH-ключа не найден. Выберите файл без расширения .pub.")
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(
        hostname=config["host"],
        port=int(config.get("port", 22)),
        username=config.get("username", "root"),
        key_filename=str(key_file),
        timeout=10,
        banner_timeout=10,
        auth_timeout=10,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


def run_readonly(command: str) -> str:
    with ssh_lock:
        client = ssh_client()
        try:
            _stdin, stdout, stderr = client.exec_command(command, timeout=20)
            out = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            if err:
                out += "\n" + err
            return out[:20000]
        finally:
            client.close()


@mcp.tool()
def server_status() -> str:
    """Показывает hostname, uptime, загрузку и свободное место VPS. Только чтение."""
    return run_readonly("hostname; uptime; df -h /; free -h")


@mcp.tool()
def service_status(service: str = "ssh") -> str:
    """Проверяет состояние одной systemd-службы. Не изменяет сервер."""
    if not service or not all(c.isalnum() or c in "@_.-\\" for c in service):
        raise ValueError("Недопустимое имя службы.")
    return run_readonly("systemctl is-active " + service + "; systemctl status " + service + " --no-pager -l")


@mcp.tool()
def list_project_files(relative_path: str = ".") -> str:
    """Список файлов проекта внутри настроенного каталога проекта."""
    rel = Path(relative_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Путь должен оставаться внутри каталога проекта.")
    base = config.get("project_path", "/opt/bloodrusher").rstrip("/")
    safe = str(rel).replace("'", "'\\''")
    return run_readonly("find '" + base + "/" + safe + "' -maxdepth 2 -type f -printf '%p\\n' 2>/dev/null | head -200")


@mcp.tool()
def read_project_file(relative_path: str) -> str:
    """Читает текстовый файл внутри каталога проекта; запись и изменение запрещены."""
    rel = Path(relative_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Путь должен оставаться внутри каталога проекта.")
    base = config.get("project_path", "/opt/bloodrusher").rstrip("/")
    safe = str(rel).replace("'", "'\\''")
    return run_readonly("test -f '" + base + "/" + safe + "' && head -c 20000 '" + base + "/" + safe + "' || echo 'File not found'")


def save_config() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


class BridgeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Bloodrusher Bridge")
        root.geometry("650x510")
        root.minsize(620, 490)
        root.resizable(True, True)

        self.mcp_server: uvicorn.Server | None = None
        self.mcp_thread: threading.Thread | None = None
        self.vars: dict[str, tk.StringVar] = {}

        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Bloodrusher Bridge", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(frame, text="SSH → FirstVDS  |  MCP Streamable HTTP").pack(anchor="w", pady=(0, 14))

        fields = [
            ("Адрес VPS", "host"),
            ("Пользователь SSH", "username"),
            ("Порт SSH", "port"),
            ("Путь к приватному SSH-ключу", "key_path"),
            ("Каталог проекта на VPS", "project_path"),
        ]
        for label, key in fields:
            ttk.Label(frame, text=label).pack(anchor="w")
            row = ttk.Frame(frame)
            row.pack(fill="x", pady=(2, 7))
            var = tk.StringVar(value=str(config.get(key, "")))
            self.vars[key] = var
            ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
            if key == "key_path":
                ttk.Button(row, text="Обзор…", command=self.pick_key).pack(side="left", padx=(6, 0))

        self.status = tk.StringVar(value="Остановлено")
        ttk.Label(frame, textvariable=self.status, wraplength=590).pack(anchor="w", pady=(5, 8))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=4)
        ttk.Button(buttons, text="Сохранить настройки", command=self.save).pack(side="left")
        ttk.Button(buttons, text="Проверить SSH", command=self.test_ssh).pack(side="left", padx=6)
        self.start_button = ttk.Button(buttons, text="Запустить MCP", command=self.start_mcp)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(buttons, text="Остановить MCP", command=self.stop_mcp, state="disabled")
        self.stop_button.pack(side="left", padx=6)

        ttk.Separator(frame).pack(fill="x", pady=10)
        ttk.Label(frame, text="Локальный MCP-адрес: http://127.0.0.1:8765/mcp").pack(anchor="w")
        ttk.Label(
            frame,
            text="Доступен только на этом компьютере. Для подключения внешнего клиента потребуется защищённый HTTPS-туннель. Не открывайте порт 8765 напрямую в интернет.",
            wraplength=590,
        ).pack(anchor="w", pady=(5, 0))

        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def pick_key(self):
        path = filedialog.askopenfilename(
            title="Выберите приватный SSH-ключ (без .pub)",
            initialdir=str(Path.home() / ".ssh"),
        )
        if path:
            self.vars["key_path"].set(path)

    def save(self) -> bool:
        try:
            new_values = {key: var.get().strip() for key, var in self.vars.items()}
            port = int(new_values["port"])
            if not 1 <= port <= 65535:
                raise ValueError
            if not new_values["host"]:
                raise RuntimeError("Введите адрес VPS.")
            if not new_values["username"]:
                raise RuntimeError("Введите пользователя SSH.")
            if not new_values["key_path"]:
                raise RuntimeError("Выберите приватный SSH-ключ.")
            config.update(new_values)
            config["port"] = port
            save_config()
            self.status.set("Настройки сохранены.")
            return True
        except ValueError:
            messagebox.showerror("Ошибка", "Порт SSH должен быть числом от 1 до 65535.")
        except Exception as exc:
            messagebox.showerror("Не удалось сохранить настройки", str(exc))
        return False

    def test_ssh(self):
        if not self.save():
            return
        self.status.set("Проверяю SSH-подключение…")

        def worker():
            try:
                result = run_readonly("printf 'SSH connection OK\\n'; hostname")
                message = "SSH подключён успешно: " + result.strip().replace("\n", " ")
            except Exception as exc:
                message = "Ошибка SSH: " + str(exc)
            self.root.after(0, lambda: self.status.set(message))

        threading.Thread(target=worker, daemon=True).start()

    def start_mcp(self):
        if self.mcp_thread and self.mcp_thread.is_alive():
            self.status.set("MCP уже запущен.")
            return
        if not self.save():
            return
        bind_host = str(config.get("bind_host", "127.0.0.1"))
        bind_port = int(config.get("bind_port", 8765))
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind((bind_host, bind_port))
        except OSError:
            self.status.set(f"Не удалось запустить MCP: порт {bind_port} уже занят.")
            return

        try:
            app = mcp.streamable_http_app()
            server_config = uvicorn.Config(app, host=bind_host, port=bind_port, log_level="warning", log_config=None, access_log=False)
            self.mcp_server = uvicorn.Server(server_config)
            self.status.set(f"MCP запускается: http://{bind_host}:{bind_port}/mcp")

            def worker():
                try:
                    assert self.mcp_server is not None
                    self.mcp_server.run()
                    self.root.after(0, self._mcp_stopped)
                except Exception as exc:
                    self.root.after(0, lambda error=exc: self.status.set("Ошибка MCP: " + str(error)))

            self.mcp_thread = threading.Thread(target=worker, daemon=True)
            self.mcp_thread.start()
            self.start_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
        except Exception as exc:
            self.status.set("Ошибка запуска MCP: " + str(exc))

    def stop_mcp(self):
        if self.mcp_server is not None:
            self.status.set("Останавливаю MCP…")
            self.mcp_server.should_exit = True

    def _mcp_stopped(self):
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.status.set("MCP остановлен.")

    def on_close(self):
        if self.mcp_server is not None:
            self.mcp_server.should_exit = True
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    BridgeApp(root)
    root.mainloop()
