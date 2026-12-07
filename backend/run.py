import argparse
import json
import os
import signal
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from backend.config import BASE_DIR, get_lan_ip


def is_app_healthy(port: int) -> bool:
    """Return True if our Answer Sheet Grader server is responding on the given port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("status") == "ok"
    except Exception:
        return False


def find_free_port(start_port: int) -> int | None:
    """Find the first bindable TCP port in start_port..start_port+20."""
    for p in range(start_port, start_port + 21):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", p))
                return p
            except OSError:
                continue
    return None


def stop_running_servers() -> list[int]:
    """Terminate running uvicorn/backend.run processes whose cwd matches BASE_DIR."""
    if not os.path.isdir("/proc"):
        print("当前操作系统不支持后台自动查杀，请在运行终端按 Ctrl+C（或通过任务管理器）停止服务。")
        return []
    root = os.path.realpath(BASE_DIR)
    my_pid = os.getpid()
    stopped: list[int] = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid == my_pid:
            continue
        try:
            cwd = os.path.realpath(f"/proc/{pid}/cwd")
            if cwd != root:
                continue
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if ("uvicorn" in cmd and "backend.main:app" in cmd) or "backend.run" in cmd:
                os.kill(pid, signal.SIGTERM)
                stopped.append(pid)
        except Exception:
            continue
    return stopped


def _open_when_ready(port: int) -> None:
    for _ in range(30):
        if is_app_healthy(port):
            webbrowser.open(f"http://127.0.0.1:{port}")
            return
        time.sleep(0.3)


def main() -> None:
    parser = argparse.ArgumentParser(description="智阅卡 · 答题卡自动批阅工具启动器")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")), help="服务端口（默认 8000）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--stop", action="store_true", help="停止当前运行中的智阅卡服务")
    args = parser.parse_args()

    if args.stop:
        pids = stop_running_servers()
        if pids:
            print(f"已停止智阅卡服务进程: {pids}")
        else:
            print("当前未检测到运行中的智阅卡服务。")
        return

    port = args.port
    lan_ip = get_lan_ip()

    if is_app_healthy(port):
        print("==========================================")
        print(" 智阅卡已在运行中，无需重复启动")
        print(f" 电脑访问：http://127.0.0.1:{port}")
        print(f" 手机扫码/局域网：http://{lan_ip}:{port}")
        print(" 如需停止服务，请运行：.venv/bin/python -m backend.run --stop")
        print("==========================================")
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{port}")
        return

    free_port = find_free_port(port)
    if free_port is None:
        raise SystemExit(f"错误：端口 {port}..{port + 20} 均被其他程序占用。")
    if free_port != port:
        print(f"提示：端口 {port} 已被其他程序占用，自动改用端口 {free_port}。")
        port = free_port

    print("==========================================")
    print(" 智阅卡 · 答题卡自动批阅工作台正在启动")
    print(f" 电脑访问：http://127.0.0.1:{port}")
    print(f" 手机扫码/局域网：http://{lan_ip}:{port}")
    print(" 按 Ctrl+C 或运行 .venv/bin/python -m backend.run --stop 停止服务")
    print("==========================================")

    if not args.no_browser:
        threading.Thread(target=_open_when_ready, args=(port,), daemon=True).start()

    uvicorn.run("backend.main:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
