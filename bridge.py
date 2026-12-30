from __future__ import annotations

import json
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

import paramiko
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
        raise RuntimeError("Сначала укажите адрес VPS и путь к приватному SSH-ключу в окне приложения.")
    key_file = Path(config["key_path"])
    if not key_file.is_file():
        raise RuntimeError("Файл SSH-ключа не найден.")
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(
        hostname=config["host"],
        port=int(config.get("port", 22)),
        username=config.get("username", "root"),
        key_filename=str(key_file),
        timeout=8,
        banner_timeout=8,
        auth_timeout=8,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


def run_readonly(command: str) -> str:
    with ssh_lock:
        client = ssh_client()
        try:
            _stdin, stdout, stderr = client.exec_command(command, timeout=15)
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
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


class BridgeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Bloodrusher Bridge")
        root.geometry("540x390")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Bloodrusher Bridge", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(frame, text="SSH → FirstVDS  |  MCP Streamable HTTP").pack(anchor="w", pady=(0, 14))
        self.vars = {}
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
        ttk.Label(frame, textvariable=self.status).pack(anchor="w", pady=5)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=8)
        ttk.Button(buttons, text="Сохранить настройки", command=self.save).pack(side="left")
        ttk.Button(buttons, text="Проверить SSH", command=self.test_ssh).pack(side="left", padx=6)
        ttk.Button(buttons, text="Запустить MCP", command=self.start_mcp).pack(side="left")
        ttk.Label(frame, text="MCP URL: http://127.0.0.1:8765/mcp", foreground="#555").pack(anchor="w", pady=(8, 0))
        ttk.Label(frame, text="По умолчанию доступен только с этого компьютера. Не публикуйте порт в интернет.", wraplength=490).pack(anchor="w", pady=(4, 0))

    def pick_key(self):
        path = filedialog.askopenfilename(title="Выберите приватный SSH-ключ")
        if path:
            self.vars["key_path"].set(path)

    def save(self):
        try:
            for key, var in self.vars.items():
                config[key] = int(var.get()) if key == "port" else var.get().strip()
            save_config()
            self.status.set("Настройки сохранены.")
        except ValueError:
            messagebox.showerror("Ошибка", "Порт SSH должен быть числом.")

    def test_ssh(self):
        self.save()
        def worker():
            try:
                result = run_readonly("printf 'SSH connection OK\\n'; hostname")
                self.root.after(0, lambda: self.status.set("SSH успешно подключён: " + result.strip().replace("\n", " ")))
            except Exception as exc:
                self.root.after(0, lambda: self.status.set("Ошибка SSH: " + str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def start_mcp(self):
        self.save()
        self.status.set("MCP запускается на localhost:8765 …")
        def worker():
            try:
                mcp.settings.host = config.get("bind_host", "127.0.0.1")
                mcp.settings.port = int(config.get("bind_port", 8765))
                mcp.run(transport="streamable-http")
            except Exception as exc:
                self.root.after(0, lambda: self.status.set("Ошибка MCP: " + str(exc)))
        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    BridgeApp(root)
    root.mainloop()
