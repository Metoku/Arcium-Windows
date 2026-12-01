"""Exercise the packaged GPUI sidebar and live WebView2 documents on Windows."""
import ctypes
from ctypes import wintypes as win
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from PIL import ImageGrab
import queue
import re
import tempfile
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


PAGE_COLORS = {"/one": "#27c586", "/two": "#bf616a", "/work": "#658ad9", "/removed": "#cbb546"}


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/state':
            events.put(parse_qs(url.query))
            self.send_response(204)
            self.end_headers()
            return
        if url.path not in ['/one', '/two', '/work', '/removed']:
            self.send_error(404)
            return
        # The nonce and the unsaved field value exist only in this document.
        body = b"""<!doctype html><title>Live tab test</title><input id="draft">
<script>
const nonce = crypto.randomUUID();
const field = document.getElementById('draft');
field.value = 'unsaved-' + nonce;
function report() {
  const q = new URLSearchParams({path:location.pathname, nonce, draft:field.value,extension:document.documentElement.dataset.extension || 'none'});
  fetch('/state?' + q, {cache:'no-store'});
}
report(); setInterval(report, 350);
</script>"""
        body += f"<style>html {{ background: {PAGE_COLORS[url.path]} }}</style>".encode()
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


def report(path, extension=None):
    def read():
        try:
            event = events.get_nowait()
        except queue.Empty:
            return None
        if event['path'] != [path]:
            return None
        marker = event['extension'][0]
        if extension is True and not re.fullmatch('[a-p]{32}', marker):
            return None
        if extension is False and marker != 'none':
            raise AssertionError("Removed extension still running: " + marker)
        return event
    result = wait_for(read, 'live document ' + path)
    nonce = result['nonce'][0]
    assert result['draft'] == ['unsaved-' + nonce], result
    return nonce


def check_page_pixels(path):
    expected = bytes.fromhex(PAGE_COLORS[path][1:])
    def visible():
        bounds = win.RECT()
        if not user.GetClientRect(window, ctypes.byref(bounds)):
            raise ctypes.WinError()
        origin = win.POINT()
        if not user.ClientToScreen(window, ctypes.byref(origin)):
            raise ctypes.WinError()
        # Sample the actual desktop, including GPUI and native child windows.
        x, y = origin.x + (bounds.right + round(244 * scale)) // 2, origin.y + bounds.bottom // 2
        rgb = ImageGrab.grab(bbox=(x, y, x + 1, y + 1), all_screens=True).getpixel((0, 0))
        return all(abs(a - b) <= 5 for a, b in zip(rgb, expected))
    wait_for(visible, 'visible page pixels for ' + path, timeout=15)


def open_site(path):
    click(340, 23)
    for c in f'http://127.0.0.1:{server.server_port}{path}':
        post(0x102, ord(c), 1)
    click(width - 25, 23)
    nonce = report(path)
    check_page_pixels(path)
    handles = children()
    assert len(handles) == 1, handles
    return handles[0], nonce


def restored(path, handle, nonce):
    wait_for(lambda: children() == [handle], 'restored child window ' + path)
    # Discard pre-switch reports and require a fresh heartbeat from the same DOM.
    while not events.empty():
        events.get_nowait()
    assert report(path) == nonce, 'Document was reloaded: ' + path
    check_page_pixels(path)


def choose_extension(folder):
    from pywinauto import Desktop
    pid = win.DWORD()
    user.GetWindowThreadProcessId(window, ctypes.byref(pid))
    click(width - 105, 23)  # Extensions
    time.sleep(1)
    click(342, 63)  # Load unpacked folder
    dialog = Desktop(backend='win32').window(process=pid.value, class_name='#32770')
    dialog.wait('visible', timeout=20)
    picker = dialog.wrapper_object()
    # The address/search bar has its own Edit control. Target the shell
    # dialog's file-name combo, where Windows expects the selected folder.
    inputs = [c for c in picker.descendants(class_name='Edit') if c.is_visible()]
    print('Picker fields:', [(c.control_id(), c.parent().control_id(), c.rectangle())
                             for c in inputs], flush=True)
    edit = next((c for c in inputs if c.parent().control_id() == 1148
                 or c.control_id() == 1152), None)
    if edit is None:
        edit = max(inputs, key=lambda c: c.rectangle().top)
    edit.set_edit_text(str(folder))
    ok = dialog.child_window(control_id=1).wrapper_object()
    ok.click()
    # A folder picker may navigate into the typed folder on the first OK.
    time.sleep(1)
    if user.IsWindowVisible(picker.handle):
        ok.click()
    wait_for(lambda: not user.IsWindowVisible(picker.handle), 'folder picker to close', 10)
    time.sleep(1)
    click(width - 105, 23)


with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(('127.0.0.1', 0), Site) as server:
    folder = Path(temp)
    (folder / 'manifest.json').write_text(json.dumps({
        'manifest_version': 3, 'name': 'Probe', 'version': '1.0',
        'content_scripts': [{'matches': ['http://127.0.0.1/*'], 'js': ['mark.js'],
                             'run_at': 'document_start'}],
    }), encoding='utf-8')
    (folder / 'mark.js').write_text("document.addEventListener('DOMContentLoaded', () => {"
                                   "document.documentElement.dataset.extension = chrome.runtime.id; });",
                                   encoding='utf-8')
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(1)
    one = open_site('/one')
    user.ShowWindow(window, 3)  # SW_MAXIMIZE
    wait_for(lambda: user.IsZoomed(window), 'maximized shell')
    check_page_pixels('/one')
    user.ShowWindow(window, 9)  # SW_RESTORE
    wait_for(lambda: not user.IsZoomed(window), 'restored shell')
    check_page_pixels('/one')
    report('/one', extension=False)
    choose_extension(folder)
    click(92, height-108)  # New Tab
    wait_for(lambda: not children(), 'empty new tab')
    two = open_site('/two')
    report('/two', extension=True)
    click(84, 171)  # first Personal tab
    restored('/one', *one)
    click(85, 99)  # Work
    wait_for(lambda: not children(), 'empty Work tab')
    work = open_site('/work')
    report('/work', extension=True)
    click(85, 59)  # Personal
    restored('/one', *one)
    click(85, height-27)  # Clear background tabs
    wait_for(lambda: two[0] not in children(False), 'closed background webview')
    click(85, 99)
    restored('/work', *work)
    click(width - 105, 23)
    time.sleep(0.8)
    # WebView2 can return built-in extensions alongside Probe. Use OCR to
    # select the named row in the real UI, and keep the screenshot on failure.
    import pytesseract
    import shutil
    tool = shutil.which('tesseract') or r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    pytesseract.pytesseract.tesseract_cmd = tool
    origin = win.POINT()
    user.ClientToScreen(window, ctypes.byref(origin))
    bounds = (origin.x + round(244 * scale), origin.y + round(42 * scale),
              origin.x + round(width * scale), origin.y + round(238 * scale))
    image = ImageGrab.grab(bbox=bounds)
    image.save('target/extension-panel.png')
    words = pytesseract.image_to_data(image.resize((image.width*3, image.height*3)),
                                      config='--psm 6', output_type=pytesseract.Output.DICT)
    print('Visible extension controls:', words['text'], flush=True)
    probe = next(i for i, word in enumerate(words['text']) if word.strip().casefold() == 'probe')
    click(244 + (words['left'][probe] + words['width'][probe]/2)/(3*scale),
          42 + (words['top'][probe] + words['height'][probe]/2)/(3*scale))
    time.sleep(2)
    click(width - 105, 23)
    click(92, height-108)
    open_site('/removed')
    report('/removed', extension=False)
    server.shutdown()
print('Verified unpacked MV3 install, content scripts across Spaces, and removal.')
print('Verified visible page pixels across navigation, maximize/restore, tabs and Spaces.')
print('Verified live HTTP navigation, tab and Space switching, unsaved form state and webview disposal.')
