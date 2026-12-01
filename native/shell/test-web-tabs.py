"""Exercise the packaged GPUI sidebar and live WebView2 documents on Windows."""
import ctypes
from ctypes import wintypes as win
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from PIL import ImageGrab
from pywinauto import clipboard, mouse
from pywinauto.keyboard import send_keys
import pytesseract
import queue
import re
import shutil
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
pytesseract.pytesseract.tesseract_cmd = shutil.which('tesseract') or r'C:\Program Files\Tesseract-OCR\tesseract.exe'


def failure_screenshot(kind, value, trace):
    ImageGrab.grab(all_screens=True).save('target/navigation.png')
    sys.__excepthook__(kind, value, trace)


sys.excepthook = failure_screenshot


PAGE_COLORS = {"/one": "#27c586", "/two": "#bf616a", "/work": "#658ad9", "/removed": "#cbb546", "/next": "#7b60ab"}


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/state':
            events.put(parse_qs(url.query))
            self.send_response(204)
            self.end_headers()
            return
        if url.path not in PAGE_COLORS:
            self.send_error(404)
            return
        # The nonce and the unsaved field value exist only in this document.
        body = b"""<!doctype html><title>Live tab test</title><input id="draft">
<button style="position:absolute;left:20px;top:60px;width:150px;height:30px"
  onclick="history.pushState({}, '', '#section'); document.title='Next section'; report()">Same document</button>
<script>
document.title = location.pathname.slice(1) + ' page';
const nonce = crypto.randomUUID();
const field = document.getElementById('draft');
field.value = 'unsaved-' + nonce;
function report() {
  const q = new URLSearchParams({path:location.pathname, nonce, draft:field.value, hash:location.hash, extension:document.documentElement.dataset.extension || 'none'});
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
    # Real input also transfers OS focus from WebView2 back to GPUI.
    point = win.POINT(round(x * scale), round(y * scale))
    user.ClientToScreen(window, ctypes.byref(point))
    mouse.click(coords=(point.x, point.y))
    time.sleep(0.18)


def discard_reports():
    while not events.empty():
        events.get_nowait()


def children(visible_only=True):
    handles = []
    previous = 0
    while child := user.FindWindowExW(window, previous, 'WRY_WEBVIEW', None):
        if not visible_only or user.IsWindowVisible(child):
            handles.append(child)
        previous = child
    return handles


def report(path, extension=None, different_from=None, fragment=None):
    def read():
        try:
            event = events.get_nowait()
        except queue.Empty:
            return None
        if event['path'] != [path]:
            return None
        if different_from is not None and event['nonce'] == [different_from]:
            return None
        if fragment is not None and event.get('hash', [''])[0] != fragment:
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
    click(width - 250, 23)
    send_keys('^a')
    for c in f'http://127.0.0.1:{server.server_port}{path}':
        post(0x102, ord(c), 1)
    discard_reports()
    click(width - 25, 23)
    nonce = report(path)
    check_page_pixels(path)
    handles = children()
    assert len(handles) == 1, handles
    return handles[0], nonce


def check_address(path):
    expected = f'http://127.0.0.1:{server.server_port}{path}'
    def read():
        click(width - 250, 23)
        send_keys('^a^c')
        return clipboard.GetData() == expected
    wait_for(read, 'address bar ' + path)


def history_to(x, path):
    # Allow the asynchronous history notification to update disabled controls.
    time.sleep(0.4)
    discard_reports()
    click(x, 23)
    check_page_pixels(path)
    check_address(path)
    return report(path)


def check_title(title):
    def read():
        point = win.POINT()
        user.ClientToScreen(window, ctypes.byref(point))
        bounds = (point.x + round(12*scale), point.y + round(156*scale),
                  point.x + round(196*scale), point.y + round(188*scale))
        image = ImageGrab.grab(bbox=bounds)
        words = pytesseract.image_to_string(image.resize((image.width*3, image.height*3)), config='--psm 7')
        return title.casefold() in words.casefold()
    wait_for(read, 'tab title ' + title, timeout=15)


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
    check_title('one page')
    user.ShowWindow(window, 3)  # SW_MAXIMIZE
    wait_for(lambda: user.IsZoomed(window), 'maximized shell')
    check_page_pixels('/one')
    user.ShowWindow(window, 9)  # SW_RESTORE
    wait_for(lambda: not user.IsZoomed(window), 'restored shell')
    check_page_pixels('/one')
    report('/one', extension=False)
    choose_extension(folder)
    click(434, 23)  # Reload an already open page after extension installation.
    one = (one[0], report('/one', extension=True, different_from=one[1]))
    check_page_pixels('/one')
    next_page = open_site('/next')
    assert next_page[0] == one[0], 'Navigation replaced the tab webview'
    history_to(280, '/one')  # Back
    history_to(354, '/next')  # Forward
    before_reload = report('/next')
    click(434, 23)
    after_reload = report('/next', extension=True, different_from=before_reload)
    check_page_pixels('/next')
    # Exercise a same-document history entry through the real page button.
    bounds = win.RECT()
    user.GetWindowRect(next_page[0], ctypes.byref(bounds))
    mouse.click(coords=(bounds.left + round(95*scale), bounds.top + round(75*scale)))
    assert report('/next', fragment='#section') == after_reload
    check_address('/next#section')
    check_title('Next section')
    history_to(280, '/next')
    assert report('/next', fragment='') == after_reload
    click(354, 23)
    check_address('/next#section')
    assert report('/next', fragment='#section') == after_reload
    one = open_site('/one')
    click(92, height-108)  # New Tab
    wait_for(lambda: not children(), 'empty new tab')
    two = open_site('/two')
    report('/two', extension=True)
    click(216, 208)  # Close the selected second tab and select its neighbor.
    restored('/one', *one)
    wait_for(lambda: two[0] not in children(False), 'closed active webview')
    click(92, height-108)
    two = open_site('/two')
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
    removed = open_site('/removed')
    report('/removed', extension=False)
    click(216, 171)  # Close a background tab without changing selection.
    restored('/removed', *removed)
    wait_for(lambda: work[0] not in children(False), 'closed Work background webview')
    click(216, 171)  # Close the last Work tab; a fresh empty tab remains.
    wait_for(lambda: not children(), 'empty replacement for the last tab')
    wait_for(lambda: removed[0] not in children(False), 'closed last webview')
    click(85, 59)
    restored('/one', *one)  # The other Space was left intact.
    click(85, 99)
    fresh = open_site('/removed')
    time.sleep(0.4)
    click(280, 23)  # Back is disabled in a fresh tab with no history.
    restored('/removed', *fresh)
    check_address('/removed')
    server.shutdown()
print('Verified Back, Forward, Reload, live page titles, same-document URLs, and active/background/last-tab closing.')
print('Verified unpacked MV3 install, content scripts across Spaces, and removal.')
print('Verified visible page pixels across navigation, maximize/restore, tabs and Spaces.')
print('Verified live HTTP navigation, tab and Space switching, unsaved form state and webview disposal.')
