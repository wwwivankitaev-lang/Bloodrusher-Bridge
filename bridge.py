from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import paramiko
import uvicorn
from mcp.server.fastmcp import FastMCP
from admin_tools import register_admin_tools
from transfer_tools import register_transfer_tools
from server_tools import register_server_tools
from git_tools import register_git_tools
from dev_tools import register_dev_tools
from database_tools import register_database_tools
from operations_tools import register_operations_tools

APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "BloodrusherBridge"
CONFIG_PATH = APP_DIR / "config.json"
SECRET_PATH = APP_DIR / "runtime_key.dpapi"
LOG_PATH = APP_DIR / "tunnel-client.log"
APP_DIR.mkdir(parents=True, exist_ok=True)
DEFAULT_TUNNEL_ID = "tunnel_6b35232ccd0881918203aa49625177ee"

config = {
    "host": "", "username": "root", "key_path": "", "port": 22,
    "project_path": "/opt/bloodrusher", "bind_host": "127.0.0.1",
    "bind_port": 8765, "tunnel_id": DEFAULT_TUNNEL_ID,
}
if CONFIG_PATH.exists():
    try:
        config.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except Exception:
        pass

mcp = FastMCP("Bloodrusher Bridge")
ssh_lock = threading.Lock()


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob(data: bytes):
    buffer = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer


def protect_secret(secret: str) -> None:
    if os.name != "nt":
        raise RuntimeError("Защищённое хранение ключа поддерживается только в Windows.")
    raw, keepalive = _blob(secret.encode("utf-8"))
    encrypted = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(raw), "Bloodrusher Bridge runtime key", None, None, None, 0, ctypes.byref(encrypted)):
        raise ctypes.WinError()
    try:
        SECRET_PATH.write_bytes(ctypes.string_at(encrypted.pbData, encrypted.cbData))
    finally:
        ctypes.windll.kernel32.LocalFree(encrypted.pbData)


def load_secret() -> str:
    if not SECRET_PATH.exists() or os.name != "nt":
        return ""
    data, keepalive = _blob(SECRET_PATH.read_bytes())
    decrypted = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(data), None, None, None, None, 0, ctypes.byref(decrypted)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(decrypted.pbData, decrypted.cbData).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(decrypted.pbData)


def tunnel_client_path() -> Path:
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys._MEIPASS) / "tunnel-client.exe")
    candidates += [Path(__file__).resolve().parent / "tunnel-client.exe", APP_DIR / "bin" / "tunnel-client.exe"]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("Не найден tunnel-client.exe. Установите свежую сборку Bloodrusher Bridge.")


def ssh_client() -> paramiko.SSHClient:
    if not config.get("host") or not config.get("key_path"):
        raise RuntimeError("Укажите адрес VPS и путь к приватному SSH-ключу.")
    key_file = Path(config["key_path"]).expanduser()
    if not key_file.is_file():
        raise RuntimeError("Файл приватного SSH-ключа не найден. Выберите файл без расширения .pub.")
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(hostname=config["host"], port=int(config.get("port", 22)), username=config.get("username", "root"),
                   key_filename=str(key_file), timeout=10, banner_timeout=10, auth_timeout=10,
                   look_for_keys=False, allow_agent=False)
    return client


def run_readonly(command: str, timeout: int = 20) -> str:
    """Execute a command with bounded, non-deadlocking stdout/stderr collection."""
    import time
    with ssh_lock:
        client = ssh_client()
        try:
            _stdin, stdout, _stderr = client.exec_command(command, timeout=timeout)
            channel = stdout.channel
            out_chunks, err_chunks = [], []
            out_size = err_size = 0
            deadline = time.monotonic() + timeout
            limit = 20000
            while True:
                progressed = False
                while channel.recv_ready():
                    chunk = channel.recv(4096)
                    if not chunk:
                        break
                    room = max(0, limit - out_size)
                    if room:
                        out_chunks.append(chunk[:room])
                        out_size += min(room, len(chunk))
                    progressed = True
                while channel.recv_stderr_ready():
                    chunk = channel.recv_stderr(4096)
                    if not chunk:
                        break
                    room = max(0, limit - err_size)
                    if room:
                        err_chunks.append(chunk[:room])
                        err_size += min(room, len(chunk))
                    progressed = True
                if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                    break
                if time.monotonic() >= deadline:
                    channel.close()
                    raise TimeoutError(f"SSH-команда превысила таймаут {timeout} секунд.")
                if not progressed:
                    time.sleep(0.02)
            exit_code = channel.recv_exit_status()
            out = b"".join(out_chunks).decode("utf-8", "replace")
            err = b"".join(err_chunks).decode("utf-8", "replace")
            if err:
                out += "\n[stderr]\n" + err
            if out_size >= limit or err_size >= limit:
                out += "\n[output truncated]"
            return out[:20000] + f"\n[exit_code={exit_code}]"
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


# Register expanded administrative tools. Risky shell operations require a
# prepare -> explicit user approval in chat -> execute handshake.
prepare_admin_operation = register_admin_tools(mcp, run_readonly, lambda: config.get("project_path", "/opt/bloodrusher"), APP_DIR)
register_transfer_tools(mcp, ssh_client, lambda: config.get("project_path", "/opt/bloodrusher"))
register_server_tools(mcp, run_readonly)
register_git_tools(mcp, run_readonly, lambda: config.get("project_path", "/opt/bloodrusher"))
register_operations_tools(mcp, prepare_admin_operation, lambda: config.get("project_path", "/opt/bloodrusher"))
register_dev_tools(mcp, run_readonly, lambda: config.get("project_path", "/opt/bloodrusher"))
register_database_tools(mcp, run_readonly)


def save_config() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


class BridgeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Bloodrusher Bridge")
        root.geometry("760x790")
        root.minsize(700, 740)
        self.mcp_server = None
        self.mcp_thread = None
        self.tunnel_process = None
        self.vars = {}

        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Bloodrusher Bridge", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Windows control panel  |  FirstVDS SSH  |  OpenAI Secure MCP Tunnel").pack(anchor="w", pady=(0, 12))

        for label, key in [("Адрес VPS", "host"), ("Пользователь SSH", "username"), ("Порт SSH", "port"),
                           ("Путь к приватному SSH-ключу", "key_path"), ("Каталог проекта на VPS", "project_path")]:
            ttk.Label(frame, text=label).pack(anchor="w")
            row = ttk.Frame(frame)
            row.pack(fill="x", pady=(2, 6))
            var = tk.StringVar(value=str(config.get(key, "")))
            self.vars[key] = var
            ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
            if key == "key_path":
                ttk.Button(row, text="Обзор…", command=self.pick_key).pack(side="left", padx=(6, 0))

        ttk.Separator(frame).pack(fill="x", pady=9)
        ttk.Label(frame, text="OpenAI Secure MCP Tunnel", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Tunnel ID").pack(anchor="w", pady=(5, 0))
        self.tunnel_id_var = tk.StringVar(value=str(config.get("tunnel_id", DEFAULT_TUNNEL_ID)))
        ttk.Entry(frame, textvariable=self.tunnel_id_var).pack(fill="x", pady=(2, 6))
        ttk.Label(frame, text="Runtime API Key (видимый ввод; можно вставить через Ctrl+V; хранится локально с защитой Windows DPAPI)").pack(anchor="w")
        self.runtime_key_var = tk.StringVar(value="")
        try:
            self.runtime_key_var.set(load_secret())
        except Exception:
            pass
        ttk.Entry(frame, textvariable=self.runtime_key_var).pack(fill="x", pady=(2, 4))
        ttk.Label(frame, text="Ключ хранится локально с защитой Windows DPAPI и не записывается в открытый config.json. Не отправляйте его в чат или GitHub.", wraplength=700).pack(anchor="w")

        self.status = tk.StringVar(value="Остановлено")
        ttk.Label(frame, textvariable=self.status, wraplength=700).pack(anchor="w", pady=(10, 7))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=3)
        ttk.Button(buttons, text="Сохранить настройки", command=self.save).pack(side="left")
        ttk.Button(buttons, text="Проверить SSH", command=self.test_ssh).pack(side="left", padx=6)
        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=3)
        self.start_mcp_button = ttk.Button(controls, text="Запустить MCP", command=self.start_mcp)
        self.start_mcp_button.pack(side="left")
        self.stop_mcp_button = ttk.Button(controls, text="Остановить MCP", command=self.stop_mcp, state="disabled")
        self.stop_mcp_button.pack(side="left", padx=6)
        self.start_tunnel_button = ttk.Button(controls, text="Запустить Tunnel", command=self.start_tunnel)
        self.start_tunnel_button.pack(side="left", padx=(12, 0))
        self.stop_tunnel_button = ttk.Button(controls, text="Остановить Tunnel", command=self.stop_tunnel, state="disabled")
        self.stop_tunnel_button.pack(side="left", padx=6)
        self.diagnose_button = ttk.Button(frame, text="Диагностика авторизации OpenAI", command=self.diagnose_tunnel)
        self.diagnose_button.pack(anchor="w", pady=(5, 2))
        ttk.Separator(frame).pack(fill="x", pady=9)
        ttk.Label(frame, text="Локальный MCP: http://127.0.0.1:8765/mcp").pack(anchor="w")
        ttk.Label(frame, text="Tunnel ID уже задан для созданного туннеля. Для запуска нужен отдельный Runtime API Key с правами Tunnels Read + Use. Входящие порты VPS открывать не требуется.", wraplength=700).pack(anchor="w", pady=(5, 0))
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    def pick_key(self):
        path = filedialog.askopenfilename(title="Выберите приватный SSH-ключ (без .pub)", initialdir=str(Path.home() / ".ssh"))
        if path:
            self.vars["key_path"].set(path)

    def save(self) -> bool:
        try:
            values = {key: var.get().strip() for key, var in self.vars.items()}
            port = int(values["port"])
            if not 1 <= port <= 65535:
                raise ValueError
            if not values["host"] or not values["username"] or not values["key_path"]:
                raise RuntimeError("Заполните адрес VPS, пользователя SSH и путь к приватному ключу.")
            tunnel_id = self.tunnel_id_var.get().strip()
            if not tunnel_id.startswith("tunnel_"):
                raise RuntimeError("Проверьте Tunnel ID: он должен начинаться с tunnel_.")
            config.update(values)
            config["port"] = port
            config["tunnel_id"] = tunnel_id
            save_config()
            secret = self.runtime_key_var.get().strip()
            if secret:
                protect_secret(secret)
                key_status = "Runtime API Key сохранён в защищённом хранилище Windows DPAPI."
            else:
                # An empty field means an explicit request to remove the previously saved key.
                # Do not leave an older DPAPI credential silently active on disk.
                try:
                    SECRET_PATH.unlink(missing_ok=True)
                except OSError as exc:
                    raise RuntimeError("Не удалось удалить сохранённый Runtime API Key: " + str(exc))
                if self.tunnel_process and self.tunnel_process.poll() is None:
                    self.stop_tunnel()
                key_status = "Runtime API Key очищен и удалён из защищённого хранилища. Tunnel не запущен."
            self.status.set("Настройки сохранены. " + key_status)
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

    def start_mcp(self) -> bool:
        if self.mcp_thread and self.mcp_thread.is_alive():
            self.status.set("MCP уже запущен.")
            return True
        bind_host, bind_port = str(config.get("bind_host", "127.0.0.1")), int(config.get("bind_port", 8765))
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((bind_host, bind_port))
        except OSError:
            self.status.set(f"Не удалось запустить MCP: порт {bind_port} уже занят.")
            return False
        try:
            self.mcp_server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(), host=bind_host, port=bind_port,
                                                             log_level="warning", log_config=None, access_log=False))
            def worker():
                try:
                    self.mcp_server.run()
                    self.root.after(0, self._mcp_stopped)
                except Exception as exc:
                    self.root.after(0, lambda error=exc: self.status.set("Ошибка MCP: " + str(error)))
            self.mcp_thread = threading.Thread(target=worker, daemon=True)
            self.mcp_thread.start()
            self.start_mcp_button.configure(state="disabled")
            self.stop_mcp_button.configure(state="normal")
            self.status.set(f"MCP запущен локально: http://{bind_host}:{bind_port}/mcp")
            return True
        except Exception as exc:
            self.status.set("Ошибка запуска MCP: " + str(exc))
            return False

    def start_tunnel(self):
        if self.tunnel_process and self.tunnel_process.poll() is None:
            self.status.set("Tunnel уже запущен.")
            return
        if not self.save():
            return
        api_key = self.runtime_key_var.get().strip()
        if not api_key:
            messagebox.showerror("Нужен Runtime API Key", "Создайте отдельный Runtime API Key в OpenAI Platform → Organization → API keys с разрешением Tunnels Read + Use. Не используйте Admin API Key.")
            return
        try:
            client_path = tunnel_client_path()
            if not self.start_mcp():
                return
            env = os.environ.copy()
            # Force the daemon to use only the dedicated runtime key entered in this app.
            # Do not let inherited admin or generic API keys shadow the intended credential.
            env.pop("OPENAI_ADMIN_KEY", None)
            env.pop("OPENAI_API_KEY", None)
            env["CONTROL_PLANE_API_KEY"] = api_key
            env["CONTROL_PLANE_TUNNEL_ID"] = config["tunnel_id"]
            env["MCP_SERVER_URL"] = "http://127.0.0.1:8765/mcp"
            APP_DIR.mkdir(parents=True, exist_ok=True)
            log = LOG_PATH.open("a", encoding="utf-8")
            self.tunnel_process = subprocess.Popen([str(client_path), "run", "--log.level=info", "--log.format=struct-text"],
                cwd=str(APP_DIR), env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.start_tunnel_button.configure(state="disabled")
            self.stop_tunnel_button.configure(state="normal")
            self.status.set("Tunnel-client запускается. Проверяю готовность…")
            self.root.after(2500, self.check_tunnel_startup)
        except Exception as exc:
            self.status.set("Не удалось запустить Tunnel: " + str(exc))

    def check_tunnel_startup(self):
        if not self.tunnel_process:
            return
        code = self.tunnel_process.poll()
        if code is not None:
            self.start_tunnel_button.configure(state="normal")
            self.stop_tunnel_button.configure(state="disabled")
            self.status.set(f"Tunnel-client завершился с кодом {code}. Журнал: {LOG_PATH}")
            return
        self.status.set("Tunnel-client работает; проверяю /readyz…")
        self.root.after(2000, self.check_tunnel_ready)

    def check_tunnel_ready(self):
        if not self.tunnel_process or self.tunnel_process.poll() is not None:
            return
        try:
            with urllib.request.urlopen("http://127.0.0.1:8080/readyz", timeout=2) as response:
                if response.status == 200:
                    self.status.set("Локальный Tunnel Client готов (/readyz=200). Авторизация OpenAI ещё не подтверждена — запустите диагностику.")
                    return
        except Exception:
            pass
        self.status.set("Tunnel-client работает, ожидание готовности… Журнал: " + str(LOG_PATH))
        self.root.after(3000, self.check_tunnel_ready)

    def diagnose_tunnel(self):
        if not self.save():
            return
        api_key = self.runtime_key_var.get().strip()
        tunnel_id = self.tunnel_id_var.get().strip()
        if not api_key:
            messagebox.showerror("Нужен Runtime API Key", "Введите Runtime API Key с разрешениями Tunnels Read + Use.")
            return
        try:
            client_path = tunnel_client_path()
        except Exception as exc:
            messagebox.showerror("Tunnel Client не найден", str(exc))
            return

        self.diagnose_button.configure(state="disabled")
        self.status.set("Проверяю локальную конфигурацию и доступ к метаданным туннеля…")

        def worker():
            env = os.environ.copy()
            # admin tunnels get must not silently select an inherited admin key.
            env.pop("OPENAI_ADMIN_KEY", None)
            env.pop("OPENAI_API_KEY", None)
            env["CONTROL_PLANE_API_KEY"] = api_key
            env["CONTROL_PLANE_TUNNEL_ID"] = tunnel_id
            # Match the MCP target used by start_tunnel(); doctor requires a main channel.
            env["MCP_SERVER_URL"] = "http://127.0.0.1:8765/mcp"
            checks = [
                ("Локальная предварительная проверка", ["doctor", "--explain"]),
                ("Чтение метаданных туннеля именно Runtime API Key", ["admin", "--json", "tunnels", "get", tunnel_id]),
            ]
            report = ["BLOODRUSHER BRIDGE — ДИАГНОСТИКА OPENAI TUNNEL", f"Tunnel ID: {tunnel_id}",
                      "Секреты из вывода удаляются. OPENAI_ADMIN_KEY и OPENAI_API_KEY для тестов отключены."]
            for title, args in checks:
                report.extend(["", "=" * 68, title, "$ tunnel-client " + " ".join(args)])
                try:
                    result = subprocess.run(
                        [str(client_path), *args], cwd=str(APP_DIR), env=env,
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace", timeout=40,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    output = (result.stdout or "").replace(api_key, "[СКРЫТЫЙ RUNTIME API KEY]").strip()
                    report.append(f"Код завершения: {result.returncode}")
                    report.append(output[:16000] if output else "(команда не вернула текст)")
                except subprocess.TimeoutExpired:
                    report.append("ПРЕВЫШЕНО ВРЕМЯ ОЖИДАНИЯ: 40 секунд.")
                except Exception as exc:
                    report.append("ОШИБКА ЗАПУСКА: " + str(exc))
            report.extend(["", "=" * 68,
                "Интерпретация:",
                "• doctor проверяет локальную конфигурацию, наличие ключа и доступность MCP/health.",
                "• admin tunnels get проверяет чтение метаданных с CONTROL_PLANE_API_KEY.",
                "• Если get успешен, а run продолжает получать 401/403 — отдельно проверяем Tunnels Use у ключа и Use у организации/workspace, к которому привязан туннель."])
            final_report = "\n".join(report)
            self.root.after(0, lambda: self.show_diagnostic_report(final_report))

        threading.Thread(target=worker, daemon=True).start()

    def show_diagnostic_report(self, report: str):
        self.diagnose_button.configure(state="normal")
        self.status.set("Диагностика завершена. Изучите подробный отчёт.")
        window = tk.Toplevel(self.root)
        window.title("Диагностика OpenAI Secure MCP Tunnel")
        window.geometry("850x650")
        window.minsize(650, 450)
        area = tk.Text(window, wrap="word", font=("Consolas", 9), padx=10, pady=10)
        scrollbar = ttk.Scrollbar(window, orient="vertical", command=area.yview)
        area.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        area.pack(side="left", fill="both", expand=True)
        area.insert("1.0", report)
        area.configure(state="disabled")
        footer = ttk.Frame(window, padding=8)
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="Закрыть", command=window.destroy).pack(side="right")

    def stop_tunnel(self):
        if self.tunnel_process and self.tunnel_process.poll() is None:
            self.tunnel_process.terminate()
            self.status.set("Останавливаю Tunnel-client…")
        self.tunnel_process = None
        self.start_tunnel_button.configure(state="normal")
        self.stop_tunnel_button.configure(state="disabled")

    def stop_mcp(self):
        if self.mcp_server is not None:
            self.mcp_server.should_exit = True
            self.status.set("Останавливаю MCP…")

    def _mcp_stopped(self):
        self.start_mcp_button.configure(state="normal")
        self.stop_mcp_button.configure(state="disabled")
        self.status.set("MCP остановлен.")

    def on_close(self):
        if self.tunnel_process and self.tunnel_process.poll() is None:
            self.tunnel_process.terminate()
        if self.mcp_server is not None:
            self.mcp_server.should_exit = True
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    BridgeApp(root)
    root.mainloop()
