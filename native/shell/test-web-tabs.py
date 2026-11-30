"""Exercise the packaged GPUI sidebar and live WebView2 documents on Windows."""
import ctypes
from ctypes import wintypes as win
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import queue
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

user = ctypes.windll.user32
window = int(sys.argv[1])
user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
user.FindWindowExW.argtypes = [win.HWND, win.HWND, win.LPCWSTR, win.LPCWSTR]
user.FindWindowExW.restype = win.HWND
user.PostMessageW.argtypes = [win.HWND, win.UINT, win.WPARAM, win.LPARAM]
scale = user.GetDpiForWindow(window) / 96
rect = win.RECT()
assert user.GetClientRect(window, ctypes.byref(rect))
width, height = rect.right / scale, rect.bottom / scale
events = queue.Queue()


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/state':
            events.put(parse_qs(url.query))
            self.send_response(204)
            self.end_headers()
            return
        if url.path not in ['/one', '/two', '/work']:
            self.send_error(404)
            return
        # The nonce and the unsaved field value exist only in this document.
        body = b"""<!doctype html><title>Live tab test</title><input id="draft">
<script>
const nonce = crypto.randomUUID();
const field = document.getElementById('draft');
field.value = 'unsaved-' + nonce;
function report() {
  const q = new URLSearchParams({path:location.pathname, nonce, draft:field.value});
  fetch('/state?' + q, {cache:'no-store'});
}
report(); setInterval(report, 350);
</script>"""
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def wait_for(read, label, timeout=35):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = read()
        if value:
            return value
        time.sleep(0.1)
    raise RuntimeError('Timed out waiting for ' + label)


def post(message, word, data):
    if not user.PostMessageW(window, message, word, data):
        raise ctypes.WinError()


def click(x, y):
    point = (round(y * scale) << 16) | round(x * scale)
    for message, flags in [(0x200, 0), (0x201, 1), (0x202, 0)]:
        post(message, flags, point)
    time.sleep(0.18)


def children(visible_only=True):
    handles = []
    previous = 0
    while child := user.FindWindowExW(window, previous, 'WRY_WEBVIEW', None):
        if not visible_only or user.IsWindowVisible(child):
            handles.append(child)
        previous = child
    return handles


def report(path):
    def read():
        try:
            event = events.get_nowait()
        except queue.Empty:
            return None
        return event if event['path'] == [path] else None
    result = wait_for(read, 'live document ' + path)
    nonce = result['nonce'][0]
    assert result['draft'] == ['unsaved-' + nonce], result
    return nonce


def open_site(path):
    click(340, 23)
    for c in f'http://127.0.0.1:{server.server_port}{path}':
        post(0x102, ord(c), 1)
    click(width - 25, 23)
    nonce = report(path)
    handles = children()
    assert len(handles) == 1, handles
    return handles[0], nonce


def restored(path, handle, nonce):
    wait_for(lambda: children() == [handle], 'restored child window ' + path)
    # Discard pre-switch reports and require a fresh heartbeat from the same DOM.
    while not events.empty():
        events.get_nowait()
    assert report(path) == nonce, 'Document was reloaded: ' + path


with ThreadingHTTPServer(('127.0.0.1', 0), Site) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(1)
    one = open_site('/one')
    click(92, height-108)  # New Tab
    wait_for(lambda: not children(), 'empty new tab')
    two = open_site('/two')
    click(84, 171)  # first Personal tab
    restored('/one', *one)
    click(85, 99)  # Work
    wait_for(lambda: not children(), 'empty Work tab')
    work = open_site('/work')
    click(85, 59)  # Personal
    restored('/one', *one)
    click(85, height-27)  # Clear background tabs
    wait_for(lambda: two[0] not in children(False), 'closed background webview')
    click(85, 99)
    restored('/work', *work)
    server.shutdown()
print('Verified live HTTP navigation, tab and Space switching, unsaved form state and webview disposal.')
