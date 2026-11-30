"""Compare the released Windows browser and the GPUI shell using fresh profiles."""
import argparse
from collections import Counter
import ctypes
from ctypes import wintypes as win
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

import psutil

TABS = ("/article", "/table", "/form")
SETTLE = 15
INTERVAL = 3
INTERVALS = 8
user = ctypes.windll.user32
user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
user.PostMessageW.argtypes = [win.HWND, win.UINT, win.WPARAM, win.LPARAM]
enum_proc = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
user.EnumWindows.argtypes = [enum_proc, win.LPARAM]
user.GetClientRect.argtypes = [win.HWND, ctypes.POINTER(win.RECT)]
user.GetDpiForWindow.argtypes = [win.HWND]
user.GetWindowThreadProcessId.argtypes = [win.HWND, ctypes.POINTER(win.DWORD)]
user.GetWindowTextW.argtypes = [win.HWND, win.LPWSTR, ctypes.c_int]


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        page = urlsplit(self.path).path
        if page.startswith("/ready/"):
            with self.server.ready_lock:
                self.server.ready.add(page.removeprefix("/ready"))
            self.send_response(204)
            self.end_headers()
            return
        if page not in TABS:
            self.send_error(404)
            return
        contents = {
            "/article": "<p>Arcium browser comparison. A static paragraph of text.</p>" * 150,
            "/table": "<table>" + "<tr><td>Record</td><td>42</td></tr>" * 250 + "</table>",
            "/form": '<label>Draft <textarea>Example draft</textarea></label>',
        }
        body = (f'<!doctype html><meta charset=utf-8><title>{page[1:]}</title>'
                + contents[page]
                + "<script>addEventListener('load',()=>fetch('/ready'+location.pathname))</script>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def wait_for(read, description, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = read()
        if result:
            return result
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for " + description)


def shell_window(pid):
    handles = []
    @enum_proc
    def inspect(hwnd, _):
        owner = win.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value == "Arcium · GPUI prototype":
                handles.append(hwnd)
        return True
    user.EnumWindows(inspect, 0)
    return next(iter(handles), None)


def navigate_shell(hwnd, url, new_tab):
    scale = user.GetDpiForWindow(hwnd) / 96
    rect = win.RECT()
    if not user.GetClientRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError()
    def post(message, word, data):
        if not user.PostMessageW(hwnd, message, word, data):
            raise ctypes.WinError()
    def click(x, y):
        point = (round(y * scale) << 16) | round(x * scale)
        for message, flags in [(0x200, 0), (0x201, 1), (0x202, 0)]:
            post(message, flags, point)
        time.sleep(0.2)
    if new_tab:
        click(92, rect.bottom / scale - 108)
    click(340, 23)
    for c in url:
        post(0x102, ord(c), 1)
    click(rect.right / scale - 25, 23)


def collect(root, profile, shell):
    processes = set(root.children(recursive=True)) | {root}
    # WebView2 can use a broker to start the browser outside the shell PID tree.
    if shell:
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower() != "msedgewebview2.exe":
                continue
            try:
                if any(arg.casefold() == "--user-data-dir=" + str(profile).casefold()
                       for arg in p.cmdline()):
                    processes.update([p, *p.children(recursive=True)])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    return processes


kernel = ctypes.WinDLL("kernel32")
kernel.OpenThread.argtypes = [win.DWORD, win.BOOL, win.DWORD]
kernel.OpenThread.restype = win.HANDLE
kernel.GetThreadDescription.argtypes = [win.HANDLE, ctypes.POINTER(win.LPWSTR)]
kernel.GetThreadDescription.restype = ctypes.c_long
kernel.LocalFree.argtypes = [ctypes.c_void_p]
kernel.CloseHandle.argtypes = [win.HANDLE]


def thread_label(tid, ui_thread):
    if tid == ui_thread:
        return "window UI thread"
    handle = kernel.OpenThread(0x0800, False, tid)  # THREAD_QUERY_LIMITED_INFORMATION
    if handle:
        value = win.LPWSTR()
        try:
            if kernel.GetThreadDescription(handle, ctypes.byref(value)) >= 0 and value:
                return value.value or "unnamed"
        finally:
            if value:
                kernel.LocalFree(value)
            kernel.CloseHandle(handle)
    return "unnamed"


def snapshot(root, profile, shell):
    cpu, memory, threads = {}, 0, {}
    for p in collect(root, profile, shell):
        try:
            with p.oneshot():
                times = p.cpu_times()
                private = p.memory_info().private
                role = next((a for a in p.cmdline() if a.startswith("--type=")), "main")
                name = p.name().lower()
                pid = (p.pid, p.create_time())
                if shell and p == root:
                    threads = {t.id: t.user_time + t.system_time for t in p.threads()}
        except psutil.NoSuchProcess:
            continue
        memory += private
        cpu[pid] = (times.user + times.system, name + ":" + role)
    roles = sorted(role for _, role in cpu.values())
    renderer = ("msedgewebview2.exe" if shell else "chrome.exe") + ":--type=renderer"
    if renderer not in roles:
        raise RuntimeError("Renderer missing from sample: " + str(roles))
    return time.perf_counter(), memory / 2**20, cpu, roles, threads


def trace_idle_shell(target):
    # Run a separate capture after the baseline samples so tracing overhead
    # cannot affect the CPU or memory comparison.
    subprocess.run(["wpr", "-start", "CPU", "-filemode"], check=True)
    try:
        time.sleep(30)
        subprocess.run(["wpr", "-stop", str(target)], check=True)
    except BaseException:
        subprocess.run(["wpr", "-cancel"], check=False)
        raise


def trial(which, exe, profile, server, base, trace=None):
    is_shell = which == "shell"
    env = os.environ.copy()
    options = ["--user-data-dir=" + str(profile), "--no-first-run", "--no-default-browser-check"]
    if is_shell:
        env["WEBVIEW2_USER_DATA_FOLDER"] = str(profile)
    args = [] if is_shell else [*options, "--window-size=960,600", base + TABS[0]]
    with server.ready_lock:
        server.ready.clear()
    proc = subprocess.Popen([exe, *args], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    root = psutil.Process(proc.pid)
    try:
        hwnd = wait_for(lambda: shell_window(proc.pid), "GPUI window") if is_shell else None
        for i, path in enumerate(TABS):
            if is_shell:
                navigate_shell(hwnd, base + path, i > 0)
            elif i:
                subprocess.run([exe, *options, base + path], check=True, timeout=35,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            def ready():
                with server.ready_lock:
                    return path in server.ready
            wait_for(ready, which + " " + path)
        time.sleep(SETTLE)
        ui_thread = user.GetWindowThreadProcessId(hwnd, None) if is_shell else None
        wall_start = time.time()
        start, mem, previous, roles, prev_threads = snapshot(root, profile, is_shell)
        thread_names = {tid: thread_label(tid, ui_thread) for tid in prev_threads}
        process_seconds, thread_seconds = Counter(), Counter()
        last = start
        memory = [mem]
        samples = [{"seconds": 0, "private_mib": mem, "roles": roles}]
        for _ in range(INTERVALS):
            time.sleep(INTERVAL)
            now, mem, cpu, roles, threads = snapshot(root, profile, is_shell)
            interval_cpu = Counter()
            for pid, (seconds, role) in cpu.items():
                if pid in previous:
                    delta = seconds - previous[pid][0]
                elif pid[1] >= wall_start:
                    delta = seconds  # Created during the measurement.
                else:
                    continue  # No baseline for an older process newly observed.
                interval_cpu[role] += max(delta, 0)
            process_seconds.update(interval_cpu)
            for tid, seconds in threads.items():
                if tid in prev_threads:
                    thread_seconds[tid] += max(0, seconds - prev_threads[tid])
                else:
                    thread_names[tid] = thread_label(tid, ui_thread)
            prev_threads = threads
            previous = cpu
            memory.append(mem)
            samples.append({"seconds": now - start, "private_mib": mem, "roles": roles,
                            "cpu_pct_by_role": {k: 100 * v / (now - last)
                                                for k, v in interval_cpu.items()}})
            last = now
        pct = 100 / (now - start)
        by_role = {k: v * pct for k, v in process_seconds.most_common()}
        hot_threads = [{"tid": tid, "name": thread_names[tid], "cpu_one_core_pct": sec * pct}
                       for tid, sec in thread_seconds.most_common(5) if sec > 0]
        if trace is not None:
            trace_idle_shell(trace)
        return {"browser": which, "private_mib": statistics.median(memory),
                "cpu_one_core_pct": sum(by_role.values()), "cpu_pct_by_role": by_role,
                "shell_threads": hot_threads, "samples": samples}
    finally:
        processes = collect(root, profile, is_shell) if root.is_running() else []
        for p in processes:
            try:
                p.terminate()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(processes, timeout=5)
        if alive:
            raise RuntimeError("Test processes did not exit: " + str(alive))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("shell", "arcium", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--trace-dir", type=Path, help="Capture separate Windows CPU traces for shell trials")
    args = parser.parse_args()
    if args.trace_dir:
        args.trace_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    # Two trials per browser, with each browser running first in one pair.
    order = ["arcium", "shell", "shell", "arcium"]
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        server.ready = set()
        server.ready_lock = threading.Lock()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for i, which in enumerate(order):
                profile = Path(tmp, str(i))
                profile.mkdir()
                trace = args.trace_dir / f"shell-{i}.etl" if which == "shell" and args.trace_dir else None
                row = trial(which, getattr(args, which).resolve(), profile, server,
                            f"http://127.0.0.1:{server.server_port}", trace)
                rows.append(row)
                print(which, "private MiB", round(row["private_mib"], 1),
                      "CPU % of one core", round(row["cpu_one_core_pct"], 2), flush=True)
                for role, pct in row["cpu_pct_by_role"].items():
                    print(f"  {role}: {pct:.3f}%")
                for thread in row["shell_threads"]:
                    print(f'  thread {thread["tid"]} {thread["name"]}: {thread["cpu_one_core_pct"]:.3f}%')
        finally:
            server.shutdown()
    result = {"windows": platform.version(), "logical_cpus": psutil.cpu_count(),
              "pages": TABS, "settle_seconds": SETTLE, "interval_seconds": INTERVAL,
              "trials": rows}
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
