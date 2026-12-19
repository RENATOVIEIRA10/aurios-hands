#!/usr/bin/env python3
"""Morador: residente local para agentes de IA no Linux.

Roda na sessão gráfica do usuário, escuta só em 127.0.0.1:5210, recebe a
tarefa inteira numa chamada só, executa local contra o computer-use-linux
(127.0.0.1:5200) sem voltar a cada clique, devolve resultado e prova.

Sem porta pública, sem shell, sem REPL. Token em arquivo 600.
POST /task  {"steps": [...], "screenshot": true}
GET  /health

Passos:
  {"tool": "activate_window", "args": {"title": "OpenBot"}}
  {"wait_ms": 300}
  {"wait_window": {"title_contains": "OpenBot", "timeout_ms": 5000}}
  {"assert_focused": {"title_contains": "OpenBot"}}
  {"click_text": {"window_title": "App", "text": "Salvar", "timeout_ms": 5000}}
  {"retry": {"times": 3, "delay_ms": 200, "step": {...}}}
Defaults: sem print por passo e sem print devolvido durante a tarefa.
Leitura por árvore de acessibilidade primeiro. App Electron sem árvore:
cache de coordenadas relativas à janela, plano inteiro local com
condição e retry, foco conferido imediatamente antes de clicar ou
digitar. Recorte pequeno só da região necessária, cortado local com
PIL, o print cheio nunca sai do notebook. No fim, no máximo 1 jpeg
pequeno, se pedido. Resposta conta prints capturados e bytes devolvidos.

Passos v4, tecnicas adaptadas sem copiar codigo:
  deskwright e computer-use-linux (Apache-2.0 e MIT): acao semantica
  AT-SPI no widget, sem coordenada e sem print depois de cada passo.
  {"semantic_action": {"tool": "perform_action", "args": {...}}}
  {"type_local": {"text": "exemplo", "select_all": true}}
  Teclado uinput local pra texto simples, fallback MCP pro resto.
  HTTP keepalive pro cliente reaproveitar a conexao do tunel.
Passos v3, tecnicas adaptadas sem copiar codigo:
  DeskDive (MIT ou Apache-2.0): execucao local separada do
  planejamento, confirm local que a chamada nao pula, parada fisica.
  Parada so no clique fisico do usuario. Mexer no
  mouse nao para, movimento e ignorado de proposito.
  screenpipe (MIT): espera por evento e hash de frame no lugar de
  sleep fixo, captura so quando algo muda.
  computer-use-linux (MIT): run_batch numa chamada so, arvore
  semantica antes de pixel.
  {"confirm_click": {"label": "Excluir item", "step": {...}}}
  {"batch": [{"tool": "click", "args": {...}}, {"sleep_ms": 200}]}
  {"wait_change": {"crop": [0, 60, 900, 160], "timeout_ms": 3000}}
  Clique com texto destrutivo exige confirm local automatico.
Passos v2:
  {"find_in_tree": {"title": "App", "text": "Salvar"}}
  {"cache_set": {"app": "whatsapp", "element": "search", "x": 350, "y": 150}}
  {"cache_click": {"app": "whatsapp", "element": "search"}}
  {"crop": {"x": 0, "y": 60, "width": 700, "height": 140}}
  {"whatsapp_find": {"contact": "Nome do contato"}}
"""
import base64
import hashlib
import hmac
import fcntl
import re
import select
import socket
import struct
import io
import shutil
import subprocess
import http.client
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("MORADOR_PORT", "5210"))
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")
MCP_PORT = int(os.environ.get("MCP_PORT", "5200"))
MCP_TOKEN_FILE = os.path.expanduser(os.environ.get(
    "MCP_TOKEN_FILE", "~/.config/computer-use-linux/mcp-token"))
TOKEN_FILE = os.path.expanduser(os.environ.get(
    "MORADOR_TOKEN_FILE", "~/.config/morador/token"))

DEFAULTS = {"screenshot_after": False, "include_screenshot": False,
            "interactive_only": True, "include_tree": False}
VERSION = 4
CACHE_FILE = os.path.expanduser(os.environ.get(
    "MORADOR_CACHE_FILE", "~/.cache/muse-morador/cache.json"))
# Coordenadas absolutas conhecidas em 1920x1200, guardadas relativas à
# janela no primeiro uso. Validadas contra os bounds atuais a cada clique.
SEED_CACHE = {
    "whatsapp:search": {"x": 300, "y": 185, "win_w": 1920, "win_h": 1123},
    "whatsapp:first_result": {"x": 300, "y": 385, "win_w": 1920, "win_h": 1123},
    "whatsapp:clear_search": {"x": 617, "y": 185, "win_w": 1920, "win_h": 1123},
    "whatsapp:header": {"x": 760, "y": 110, "win_w": 1920, "win_h": 1123},
}
STATS = {"captures": 0, "returned_image_bytes": 0}

# --- Parada so no clique fisico do usuario (v3) ---
# Le /dev/input/event* de mouse e touchpad. EV_REL e EV_ABS, ou seja
# movimento, sao ignorados de proposito: mexer no mouse nao para a
# tarefa, porque as vezes mexe sozinho. So EV_KEY de botao do mouse
# pressionado para. Clique sintetico do proprio morador fica numa
# janela curta de supressao pra nao parar a si mesmo.
EV_KEY, EV_REL, EV_ABS = 1, 2, 3
BTN_CODES = {0x110, 0x111, 0x112, 0x113, 0x114}  # left right middle side extra
EVENT = struct.Struct("qqHHi")
STOP = {"event": threading.Event(), "info": None,
        "ignored_movements": 0, "suppressed_own": 0,
        "own_click_until": 0.0, "paused": False, "active": False}
GUARD = {"devices": [], "readable": [], "error": None}


def mark_own_click(window=0.8):
    STOP["own_click_until"] = time.time() + window


def handle_input_event(ev_type, code, value, device=""):
    """Um evento evdev. Devolve True se parou a tarefa."""
    if ev_type in (EV_REL, EV_ABS):
        STOP["ignored_movements"] += 1
        return False
    if ev_type != EV_KEY or code not in BTN_CODES or value != 1:
        return False
    if not STOP["active"] or STOP["paused"]:
        return False
    if time.time() < STOP["own_click_until"]:
        STOP["suppressed_own"] += 1
        return False
    STOP["info"] = {"device": device, "code": hex(code),
                    "at": round(time.time(), 3)}
    STOP["event"].set()
    return True


def _guard_devices():
    found = []
    base = "/sys/class/input"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return found
    for entry in names:
        if not entry.startswith("event"):
            continue
        try:
            with open(os.path.join(base, entry, "device", "name")) as f:
                name = f.read().strip()
        except OSError:
            continue
        low = name.lower()
        if any(k in low for k in ("virtual", "uinput", "ydotool",
                                  "computer-use", "keyboard")):
            continue
        if "mouse" in low or "touchpad" in low or "trackpoint" in low:
            found.append((f"/dev/input/{entry}", name))
    return found


def _guard_loop():
    fds = {}
    for path, name in _guard_devices():
        GUARD["devices"].append({"path": path, "name": name})
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            fds[fd] = name
            GUARD["readable"].append(path)
        except OSError as e:
            GUARD["error"] = f"{path}: {e.strerror or e}"
    if not fds:
        return
    while True:
        try:
            ready, _, _ = select.select(list(fds), [], [], 5)
        except (OSError, ValueError):
            return
        for fd in ready:
            try:
                data = os.read(fd, EVENT.size * 64)
            except OSError:
                continue
            for off in range(0, len(data) - EVENT.size + 1, EVENT.size):
                _, _, ev_type, code, value = EVENT.unpack_from(data, off)
                handle_input_event(ev_type, code, value, fds[fd])


def start_guard():
    threading.Thread(target=_guard_loop, daemon=True,
                     name="click-guard").start()


def stopped():
    return STOP["event"].is_set()


def sleep_interruptible(seconds):
    """Espera em fatias curtas. False se o clique fisico parou."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if stopped():
            return False
        time.sleep(min(0.01, max(0.0, deadline - time.time())))
    return not stopped()


# --- Clique nativo via uinput (tecnica DeskDive, input local) ---
# Portal de input custa 150 a 200ms por clique. uinput direto custa
# milissegundos. Se /dev/uinput nao abrir, cai no clique MCP atual.
UINPUT = {"fd": None, "error": None, "screen": (1920, 1200)}


def _uinput_open():
    if UINPUT["fd"] is not None:
        return UINPUT["fd"]
    try:
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = \
            0x40045564, 0x40045565, 0x40045567
        for ev in (EV_KEY, EV_ABS):
            fcntl.ioctl(fd, UI_SET_EVBIT, ev)
        fcntl.ioctl(fd, UI_SET_KEYBIT, 0x110)
        for axis in (0, 1):
            fcntl.ioctl(fd, UI_SET_ABSBIT, axis)
        w, h = UINPUT["screen"]
        dev = struct.pack("80s4HI64i64i64i64i",
                          b"muse-morador-virtual", 0x03, 0x4d75, 0x0001,
                          1, 0, w, h, *([0] * 62), *([0] * 64),
                          *([0] * 64), *([0] * 64))
        os.write(fd, dev)
        fcntl.ioctl(fd, 0x5501)  # UI_DEV_CREATE
        time.sleep(0.05)
        UINPUT["fd"] = fd
        return fd
    except OSError as e:
        UINPUT["error"] = str(e)
        return None


def uinput_click(x, y):
    """Clique absoluto local. True se foi, False pra usar fallback."""
    fd = _uinput_open()
    if fd is None:
        return False
    mark_own_click()
    now = time.time()
    sec, usec = int(now), int((now - int(now)) * 1e6)
    events = [(EV_ABS, 0, int(x)), (EV_ABS, 1, int(y)), (0, 0, 0),
              (EV_KEY, 0x110, 1), (0, 0, 0)]
    try:
        for ev_type, code, value in events:
            os.write(fd, EVENT.pack(sec, usec, ev_type, code, value))
        time.sleep(0.03)
        for ev_type, code, value in [(EV_KEY, 0x110, 0), (0, 0, 0)]:
            os.write(fd, EVENT.pack(sec, usec, ev_type, code, value))
        return True
    except OSError as e:
        UINPUT["error"] = str(e)
        UINPUT["fd"] = None
        return False


# --- Teclado nativo via uinput (v4) ---
# type_text pelo MCP custa centenas de ms. Tecla local custa ms.
# So letras, digitos e espaco: pontuacao e acento mudam com layout
# ABNT2, entao texto fora disso cai no fallback MCP, sem risco.
UINPUT_KB = {"fd": None, "error": None}
_KEY_CODES = {"esc": 1, "backspace": 14, "tab": 15, "enter": 28,
              "ctrl": 29, "shift": 42, "space": 57}
for _i, _c in enumerate("1234567890"):
    _KEY_CODES[_c] = 2 + _i
for _row, _start in (("qwertyuiop", 16), ("asdfghjkl", 30),
                     ("zxcvbnm", 44)):
    for _i, _c in enumerate(_row):
        _KEY_CODES[_c] = _start + _i


def _uinput_keyboard_open():
    if UINPUT_KB["fd"] is not None:
        return UINPUT_KB["fd"]
    try:
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(fd, 0x40045564, EV_KEY)  # UI_SET_EVBIT
        for code in set(_KEY_CODES.values()):
            fcntl.ioctl(fd, 0x40045565, code)  # UI_SET_KEYBIT
        dev = struct.pack("80s4HI64i64i64i64i",
                          b"muse-morador-keys", 0x03, 0x4d75, 0x0002,
                          1, 0, 0, 0, *([0] * 62), *([0] * 64),
                          *([0] * 64), *([0] * 64))
        os.write(fd, dev)
        fcntl.ioctl(fd, 0x5501)  # UI_DEV_CREATE
        time.sleep(0.05)
        UINPUT_KB["fd"] = fd
        return fd
    except OSError as e:
        UINPUT_KB["error"] = str(e)
        return None


def _key_event(fd, code, value):
    now = time.time()
    sec, usec = int(now), int((now - int(now)) * 1e6)
    os.write(fd, EVENT.pack(sec, usec, EV_KEY, code, value))
    os.write(fd, EVENT.pack(sec, usec, 0, 0, 0))


def uinput_type(text, select_all=False):
    """Digita texto simples local. False pede fallback MCP."""
    if not re.fullmatch(r"[A-Za-z0-9 ]*", text or ""):
        return False
    fd = _uinput_keyboard_open()
    if fd is None:
        return False
    try:
        if select_all:
            _key_event(fd, _KEY_CODES["ctrl"], 1)
            _key_event(fd, _KEY_CODES["a"], 1)
            _key_event(fd, _KEY_CODES["a"], 0)
            _key_event(fd, _KEY_CODES["ctrl"], 0)
        for ch in text:
            code = _KEY_CODES["space" if ch == " " else ch.lower()]
            if ch.isupper():
                _key_event(fd, _KEY_CODES["shift"], 1)
            _key_event(fd, code, 1)
            _key_event(fd, code, 0)
            if ch.isupper():
                _key_event(fd, _KEY_CODES["shift"], 0)
        return True
    except OSError as e:
        UINPUT_KB["error"] = str(e)
        UINPUT_KB["fd"] = None
        return False


def load_cache():
    try:
        with open(CACHE_FILE) as f:
            return {**SEED_CACHE, **json.load(f)}
    except (OSError, ValueError):
        return dict(SEED_CACHE)


def save_cache(cache):
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    tmp = CACHE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f)
    os.replace(tmp, CACHE_FILE)


def read_token(path):
    with open(path) as f:
        return f.read().strip()


def with_defaults(name, args):
    args = dict(args or {})
    if name == "screenshot":
        return args
    for k, v in DEFAULTS.items():
        args.setdefault(k, v)
    return args


class MCP:
    """Sessão MCP persistente com o computer-use-linux local."""

    def __init__(self):
        self.conn = None
        self.sid = None
        self._id = 0
        self.token = read_token(MCP_TOKEN_FILE)

    def _connect(self):
        self.conn = http.client.HTTPConnection(MCP_HOST, MCP_PORT, timeout=90)
        self.conn.connect()
        self.conn.sock.setsockopt(socket.IPPROTO_TCP,
                                  socket.TCP_NODELAY, 1)
        self.sid = None
        self._call("initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "muse-morador", "version": "1"}})
        self._call("notifications/initialized", {}, notif=True)

    def _call(self, method, params=None, notif=False):
        self._id += 1
        body = {"jsonrpc": "2.0", "method": method}
        if not notif:
            body["id"] = self._id
        if params is not None:
            body["params"] = params
        headers = {"Authorization": "Bearer " + self.token,
                   "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.sid:
            headers["Mcp-Session-Id"] = self.sid
        self.conn.request("POST", "/mcp", json.dumps(body), headers)
        r = self.conn.getresponse()
        txt = r.read().decode()
        self.sid = r.getheader("Mcp-Session-Id") or self.sid
        if notif:
            return {}
        data = [l[5:].lstrip() for l in txt.splitlines()
                if l.startswith("data:")]
        if data:
            return json.loads("\n".join(data))
        return json.loads(txt) if txt.strip() else {}

    def tool(self, name, args=None):
        if name in ("click", "drag", "run_batch"):
            mark_own_click()
        last = None
        for attempt in (1, 2):
            try:
                if self.conn is None:
                    self._connect()
                res = self._call("tools/call", {
                    "name": name, "arguments": with_defaults(name, args)})
                break
            except (http.client.HTTPException, OSError) as e:
                last = e
                self.conn = None
                if attempt == 2:
                    raise RuntimeError(f"mcp local indisponível: {e}")
        r = res.get("result", res)
        texts = [c.get("text", "") for c in r.get("content", [])
                 if c.get("type") == "text"]
        imgs = [c["data"] for c in r.get("content", [])
                if c.get("type") == "image"]
        STATS["captures"] += len(imgs)
        return {"ok": not r.get("isError"), "texts": texts, "images": imgs}


mcp = MCP()
task_lock = threading.Lock()


def windows():
    out = mcp.tool("list_windows")
    for t in out["texts"]:
        try:
            return json.loads(t).get("windows", [])
        except ValueError:
            continue
    return []


_FOCUS_CACHE = {"at": 0.0, "title": ""}
_BOUNDS_CACHE = {}


def focused_title(fresh=False):
    if not fresh and time.time() - _FOCUS_CACHE["at"] < 0.25:
        return _FOCUS_CACHE["title"]
    out = mcp.tool("focused_window")
    for t in out["texts"]:
        try:
            w = json.loads(t).get("focused_window") or {}
            if w.get("title"):
                _FOCUS_CACHE.update(at=time.time(), title=w["title"])
                bounds = w.get("bounds") or {}
                if bounds:
                    keys = [w["title"].lower(),
                            (w.get("app_id") or "").lower(),
                            (w.get("wm_class") or "").lower()]
                    if "whatsapp" in " ".join(keys):
                        keys.append("whatsapp")
                    for key in keys:
                        if key:
                            _BOUNDS_CACHE[key] = (
                                time.time(), bounds, w["title"])
                return w["title"]
        except ValueError:
            continue
    return ""


def window_bounds(title_contains):
    key = title_contains.lower()
    hit = _BOUNDS_CACHE.get(key)
    if hit and time.time() - hit[0] < 15.0:
        return hit[1], hit[2]
    for w in windows():
        if key in (w.get("title") or "").lower():
            bounds = w.get("bounds") or {}
            _BOUNDS_CACHE[key] = (time.time(), bounds, w.get("title"))
            return bounds, w.get("title")
    return {}, None


def cache_point(app, element, title_contains):
    """Ponto do cache escalado pros bounds atuais da janela."""
    entry = load_cache().get(f"{app}:{element}")
    if not entry:
        return None, f"sem cache pra {app}:{element}"
    bounds, title = window_bounds(title_contains)
    if not bounds:
        return None, f"janela não encontrada: {title_contains}"
    x = bounds["x"] + entry["x"] * bounds["width"] / entry.get("win_w", 1920)
    y = bounds["y"] + (entry["y"] - 77) * bounds["height"] / entry.get("win_h", 1123)
    return (round(x), round(y)), title


def capture_area_file(x, y, width, height):
    """Captura so a regiao via GNOME Shell DBus, arquivo local.

    Frame cheio nunca sai do notebook e nem entra na resposta.
    Devolve caminho do png ou None pra cair no fallback MCP.
    """
    if os.environ.get("MORADOR_NO_AREA_CAPTURE"):
        return None
    path = f"/tmp/muse-morador-area-{os.getpid()}.png"
    try:
        r = subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.gnome.Shell",
             "--object-path", "/org/gnome/Shell/Screenshot",
             "--method", "org.gnome.Shell.Screenshot.ScreenshotArea",
             str(x), str(y), str(width), str(height), "false", path],
            capture_output=True, timeout=5)
        if r.returncode == 0 and os.path.exists(path)                 and os.path.getsize(path) > 0:
            return path
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def region_hash(x, y, width, height):
    """Hash perceptual barato da regiao, pra esperar mudanca local."""
    path = capture_area_file(x, y, width, height)
    if not path:
        return None
    try:
        from PIL import Image
        img = Image.open(path).convert("L").resize((32, 32))
        return hashlib.sha256(img.tobytes()).hexdigest()[:16]
    except Exception:
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def capture_crop(x, y, width, height, quality=65):
    """Captura local, corta com PIL, devolve só o recorte pequeno.

    O print cheio fica no notebook e é descartado. Conta 1 captura.
    Se tesseract existir, OCR local do recorte acompanha o resultado.
    """
    from PIL import Image
    area = capture_area_file(x, y, width, height)
    if area:
        STATS["captures"] += 1
        crop = Image.open(area).convert("RGB")
        try:
            os.unlink(area)
        except OSError:
            pass
    else:
        img = mcp.tool("screenshot", {"full_screen": True,
                                      "format": "jpeg", "scale": 1.0,
                                      "quality": 80})
        if not img["images"]:
            return None, " ".join(img["texts"])[:300], None
        full = Image.open(io.BytesIO(base64.b64decode(img["images"][0])))
        crop = full.crop((x, y, x + width, y + height))
    buf = io.BytesIO()
    crop.save(buf, "JPEG", quality=quality)
    raw = buf.getvalue()
    STATS["returned_image_bytes"] += len(raw)
    ocr = None
    if shutil.which("tesseract"):
        try:
            ocr = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", "por+eng"],
                input=raw, capture_output=True, timeout=20).stdout.decode(
                errors="replace").strip()[:500]
        except (OSError, subprocess.TimeoutExpired):
            ocr = None
    return base64.b64encode(raw).decode(), len(raw), ocr


def find_in_tree(title, text):
    out = mcp.tool("get_app_state", {"title": title, "max_nodes": 400,
                                     "interactive_only": False})
    needle = text.lower()
    for t in out["texts"]:
        try:
            tree = json.loads(t).get("accessibility_tree", [])
        except ValueError:
            continue
        for node in tree:
            name = (node.get("name") or "")
            content = ((node.get("text") or {}).get("content") or "")
            if needle in name.lower() or needle in content.lower():
                return {"ok": True, "name": name[:120],
                        "role": node.get("role"),
                        "bounds": node.get("bounds")}
        return {"ok": False, "nodes": len(tree),
                "error": f"texto não está na árvore: {text}"}
    return {"ok": False, "error": "árvore ilegível"}



def whatsapp_find(cfg):
    """Acha contato no WhatsApp Desktop sem nenhum print devolvido.

    v3: dois run_batch locais no lugar de 7 chamadas soltas, espera
    de filtro curta, foco conferido antes de cada lote, parada no
    clique fisico entre os lotes. Nao envia nada.
    """
    contact = cfg["contact"]
    sub = []

    def do(name, fn):
        s0 = time.time()
        r = fn()
        sub.append({"step": name, "ok": r.get("ok", True),
                    "seconds": round(time.time() - s0, 3),
                    **({"error": r["error"]} if r.get("error") else {})})
        return r

    def focused_wa(fresh=False):
        return "whatsapp" in focused_title(fresh=fresh).lower()

    def batch(steps):
        return mcp.tool("run_batch", {"steps": steps})

    _t0 = time.time()
    if focused_wa(fresh=True):
        sub.append({"step": "focus_check", "ok": True,
                    "seconds": round(time.time() - _t0, 3)})
    else:
        do("activate", lambda: mcp.tool("activate_window",
                                        {"title": "WhatsApp"}))
    deadline = time.time() + cfg.get("timeout_ms", 6000) / 1000
    while not focused_wa(fresh=True):
        if stopped():
            return {"kind": "whatsapp_find", "ok": False, "sub": sub,
                    "stopped_by_physical_click": True,
                    "error": "parado pelo clique fisico do usuario"}
        if time.time() > deadline:
            return {"kind": "whatsapp_find", "ok": False, "sub": sub,
                    "error": "WhatsApp nao focou"}
        time.sleep(0.03)
    search_pt, info = cache_point("whatsapp", "search", "WhatsApp")
    result_pt, info2 = cache_point("whatsapp", "first_result", "WhatsApp")
    clear_pt, _ = cache_point("whatsapp", "clear_search", "WhatsApp")
    if not search_pt or not result_pt:
        return {"kind": "whatsapp_find", "ok": False, "sub": sub,
                "error": info or info2}
    if not focused_wa():
        return {"kind": "whatsapp_find", "ok": False, "sub": sub,
                "error": "foco saiu antes da busca, abortado"}
    if uinput_click(search_pt[0], search_pt[1]):
        sub.append({"step": "uinput_click_search", "ok": True,
                    "seconds": 0.03})
        time.sleep(0.08)
        if uinput_type(contact, select_all=True):
            sub.append({"step": "uinput_type", "ok": True,
                        "seconds": 0.01})
        else:
            do("batch_type", lambda: batch([
                {"tool": "press_key", "args": {"key": "ctrl+a"}},
                {"tool": "type_text", "args": {"text": contact}},
            ]))
    else:
        do("batch_search_type", lambda: batch([
            {"tool": "click",
             "args": {"x": search_pt[0], "y": search_pt[1]}},
            {"sleep_ms": 80},
            {"tool": "press_key", "args": {"key": "ctrl+a"}},
            {"tool": "type_text", "args": {"text": contact}},
        ]))
    if not sleep_interruptible(cfg.get("filter_wait_ms", 350) / 1000):
        return {"kind": "whatsapp_find", "ok": False, "sub": sub,
                "stopped_by_physical_click": True,
                "error": "parado pelo clique fisico do usuario"}
    if not focused_wa(fresh=True):
        return {"kind": "whatsapp_find", "ok": False, "sub": sub,
                "error": "foco saiu antes do resultado, abortado"}
    if uinput_click(result_pt[0], result_pt[1]):
        sub.append({"step": "uinput_click_result", "ok": True,
                    "seconds": 0.03})
        if cfg.get("clear_search", True) and \
                sleep_interruptible(0.2) and clear_pt:
            uinput_click(clear_pt[0], clear_pt[1])
            sub.append({"step": "uinput_click_clear", "ok": True,
                        "seconds": 0.03})
    else:
        steps = [{"tool": "click",
                  "args": {"x": result_pt[0], "y": result_pt[1]}},
                 {"sleep_ms": 200}]
        if clear_pt:
            steps.append({"tool": "click",
                          "args": {"x": clear_pt[0],
                                   "y": clear_pt[1]}})
        do("batch_open_clear", lambda: batch(steps))
    ok = all(x["ok"] for x in sub) and not stopped()
    return {"kind": "whatsapp_find", "ok": ok, "contact": contact,
            "sub": sub, "prints_during": 0,
            **({"stopped_by_physical_click": True} if stopped() else {})}

DESTRUCTIVE = re.compile(
    r"excluir|apagar|deletar|remover|pagar|pagamento|comprar|"
    r"confirmar compra|resetar|delete|remove|pay|purchase|erase|wipe",
    re.IGNORECASE)


def confirm_local(label, timeout_s=30):
    """Confirmacao na tela do usuario. A chamada nao pula este gate.

    Sem resposta no prazo, nega. Durante o dialogo a parada por
    clique fisico pausa, porque o clique no Confirmar e esperado.
    """
    cmd = os.environ.get("MORADOR_CONFIRM_CMD")
    STOP["paused"] = True
    try:
        if cmd:
            r = subprocess.run(cmd, shell=True, timeout=timeout_s)
            return r.returncode == 0
        r = subprocess.run(
            ["zenity", "--question", "--title", "Muse morador",
             "--text", f"Confirmar acao destrutiva?\n\n{label}",
             "--ok-label", "Confirmar", "--cancel-label", "Cancelar",
             f"--timeout={int(timeout_s)}"],
            capture_output=True, timeout=timeout_s + 5)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        STOP["paused"] = False
        mark_own_click(0.5)


def step_label(step):
    txt = json.dumps(step, ensure_ascii=False)
    return txt[:160]


def is_destructive(step):
    if step.get("destructive"):
        return True
    return bool(DESTRUCTIVE.search(step_label(step)))


def run_step(step):
    """Executa um passo local. Devolve dict com ok e detalhe curto."""
    if stopped():
        return {"kind": "stopped", "ok": False,
                "stopped_by_physical_click": True,
                "error": "parado pelo clique fisico do usuario"}
    if "confirm_click" in step or step.get("destructive"):
        cfg = step.get("confirm_click") or {}
        inner = cfg.get("step") or {k: v for k, v in step.items()
                                    if k != "destructive"}
        label = cfg.get("label") or step_label(inner)
        if not confirm_local(label, cfg.get("timeout_s", 30)):
            return {"kind": "confirm_click", "ok": False,
                    "confirmed": False,
                    "error": "confirmacao local negada ou sem resposta"}
        r = run_step(inner)
        r["confirmed"] = True
        return r
    if "batch" in step:
        steps = []
        for st in step["batch"]:
            if is_destructive(st):
                return {"kind": "batch", "ok": False,
                        "error": "passo destrutivo em lote exige "
                                 "confirm_click separado"}
            if "sleep_ms" in st:
                steps.append({"sleep_ms": st["sleep_ms"]})
            elif "tool" in st:
                steps.append({"tool": st["tool"],
                              "args": st.get("args") or {}})
        out = mcp.tool("run_batch", {"steps": steps})
        return {"kind": "batch", "ok": out["ok"],
                "detail": " ".join(out["texts"])[:300]}
    if "wait_change" in step:
        cfg = step["wait_change"]
        x, y, w, h = cfg["crop"]
        first = region_hash(x, y, w, h)
        deadline = time.time() + cfg.get("timeout_ms", 3000) / 1000
        while time.time() < deadline:
            if stopped():
                return {"kind": "wait_change", "ok": False,
                        "stopped_by_physical_click": True,
                        "error": "parado pelo clique fisico do usuario"}
            time.sleep(cfg.get("poll_ms", 80) / 1000)
            cur = region_hash(x, y, w, h)
            if first and cur and cur != first:
                return {"kind": "wait_change", "ok": True,
                        "changed": True}
            if first is None and cur:
                first = cur
        return {"kind": "wait_change", "ok": False,
                "error": "regiao nao mudou no prazo"}
    if "wait_ms" in step:
        ok = sleep_interruptible(step["wait_ms"] / 1000)
        return {"kind": "wait_ms", "ok": ok,
                **({} if ok else
                   {"stopped_by_physical_click": True,
                    "error": "parado pelo clique fisico do usuario"})}
    if "wait_window" in step:
        cfg = step["wait_window"]
        deadline = time.time() + cfg.get("timeout_ms", 5000) / 1000
        needle = cfg["title_contains"].lower()
        while True:
            hit = [w for w in windows()
                   if needle in (w.get("title") or "").lower()]
            if hit:
                return {"kind": "wait_window", "ok": True,
                        "title": hit[0].get("title")}
            if time.time() > deadline:
                return {"kind": "wait_window", "ok": False,
                        "error": f"janela não apareceu: {cfg['title_contains']}"}
            time.sleep(cfg.get("poll_ms", 100) / 1000)
    if "assert_focused" in step:
        cfg = step["assert_focused"]
        out = mcp.tool("focused_window")
        text = " ".join(out["texts"])
        ok = cfg["title_contains"].lower() in text.lower()
        return {"kind": "assert_focused", "ok": ok,
                "detail": text[:300],
                **({} if ok else {"error": "foco diferente do esperado"})}
    if "click_text" in step:
        if is_destructive(step) and not step.get("_confirmed"):
            label = step["click_text"].get("text", "clique destrutivo")
            if not confirm_local(label):
                return {"kind": "click_text", "ok": False,
                        "confirmed": False,
                        "error": "confirmacao local negada ou sem resposta"}
        cfg = dict(step["click_text"])
        timeout = cfg.pop("timeout_ms", 5000) / 1000
        deadline = time.time() + timeout
        while True:
            out = mcp.tool("click", cfg)
            if out["ok"]:
                return {"kind": "click_text", "ok": True,
                        "detail": " ".join(out["texts"])[:300]}
            if time.time() > deadline:
                return {"kind": "click_text", "ok": False,
                        "error": " ".join(out["texts"])[:300]}
            time.sleep(0.2)

    if "find_in_tree" in step:
        cfg = step["find_in_tree"]
        return {"kind": "find_in_tree",
                **find_in_tree(cfg["title"], cfg["text"])}
    if "cache_set" in step:
        cfg = step["cache_set"]
        cache = load_cache()
        cache[f"{cfg['app']}:{cfg['element']}"] = {
            "x": cfg["x"], "y": cfg["y"],
            "win_w": cfg.get("win_w", 1920), "win_h": cfg.get("win_h", 1123)}
        save_cache(cache)
        return {"kind": "cache_set", "ok": True}
    if "cache_click" in step:
        cfg = step["cache_click"]
        point, info = cache_point(cfg["app"], cfg["element"],
                                  cfg.get("window", cfg["app"]))
        if not point:
            return {"kind": "cache_click", "ok": False, "error": info}
        if cfg.get("require_focus") and \
                cfg["require_focus"].lower() not in focused_title().lower():
            return {"kind": "cache_click", "ok": False,
                    "error": "foco saiu da janela, clique cancelado"}
        if uinput_click(point[0], point[1]):
            return {"kind": "cache_click", "ok": True, "point": point,
                    "via": "uinput"}
        out = mcp.tool("click", {"x": point[0], "y": point[1]})
        return {"kind": "cache_click", "ok": out["ok"], "point": point,
                "via": "mcp"}
    if "crop" in step:
        cfg = step["crop"]
        b64, size, ocr = capture_crop(cfg["x"], cfg["y"], cfg["width"],
                                      cfg["height"],
                                      cfg.get("quality", 65))
        if not b64:
            return {"kind": "crop", "ok": False, "error": size}
        return {"kind": "crop", "ok": True, "crop_b64": b64,
                "crop_bytes": size, "ocr": ocr}
    if "whatsapp_find" in step:
        return whatsapp_find(step["whatsapp_find"])
    if "retry" in step:
        cfg = step["retry"]
        result = {"kind": "retry", "ok": False, "error": "sem tentativa"}
        for _ in range(cfg.get("times", 3)):
            result = run_step(cfg["step"])
            if result["ok"]:
                return result
            time.sleep(cfg.get("delay_ms", 200) / 1000)
        return result
    if "semantic_action" in step:
        cfg = step["semantic_action"]
        label = cfg.get("label") or json.dumps(cfg, ensure_ascii=False)
        if DESTRUCTIVE.search(label) and not step.get("_confirmed"):
            if not confirm_local(label):
                return {"kind": "semantic_action", "ok": False,
                        "confirmed": False,
                        "error": "confirmacao local negada ou sem resposta"}
        tool = cfg.get("tool", "perform_action")
        if tool not in ("perform_action", "set_value", "click"):
            return {"kind": "semantic_action", "ok": False,
                    "error": f"tool semantica nao permitida: {tool}"}
        out = mcp.tool(tool, cfg.get("args") or {})
        return {"kind": "semantic_action", "tool": tool,
                "ok": out["ok"],
                "detail": " ".join(out["texts"])[:300],
                **({} if out["ok"] else {"error": "tool retornou erro"})}
    if "type_local" in step:
        cfg = step["type_local"]
        if uinput_type(cfg.get("text", ""),
                       select_all=bool(cfg.get("select_all"))):
            return {"kind": "type_local", "ok": True, "via": "uinput"}
        steps = []
        if cfg.get("select_all"):
            steps.append({"tool": "press_key",
                          "args": {"key": "ctrl+a"}})
        steps.append({"tool": "type_text",
                      "args": {"text": cfg.get("text", "")}})
        out = mcp.tool("run_batch", {"steps": steps})
        return {"kind": "type_local", "ok": out["ok"], "via": "mcp"}
    if "tool" in step:
        out = mcp.tool(step["tool"], step.get("args"))
        return {"kind": "tool", "tool": step["tool"], "ok": out["ok"],
                "detail": " ".join(out["texts"])[:400],
                **({} if out["ok"] else {"error": "tool retornou erro"})}
    return {"kind": "desconhecido", "ok": False,
            "error": f"passo sem forma conhecida: {list(step)[:3]}"}


def run_task(body):
    STOP["event"].clear()
    STOP["info"] = None
    STOP["ignored_movements"] = 0
    STOP["suppressed_own"] = 0
    STOP["active"] = True
    STATS["captures"] = 0
    STATS["returned_image_bytes"] = 0
    t0 = time.time()
    results = []
    ok = True
    for i, step in enumerate(body.get("steps", [])):
        s0 = time.time()
        try:
            r = run_step(step)
        except Exception as e:
            r = {"kind": "erro", "ok": False,
                 "error": f"{type(e).__name__}: {e}"}
        r["i"] = i
        r["seconds"] = round(time.time() - s0, 3)
        results.append(r)
        if not r["ok"]:
            ok = False
            if body.get("stop_on_error", True):
                break
    out = {"ok": ok, "seconds": round(time.time() - t0, 3),
           "steps": results}
    out["prints_during"] = STATS["captures"]
    shot = body.get("screenshot")
    if shot:
        cfg = shot if isinstance(shot, dict) else {}
        s0 = time.time()
        if cfg.get("crop"):
            x, y, w, h = cfg["crop"]
            b64, size, ocr = capture_crop(x, y, w, h,
                                          cfg.get("quality", 65))
            if b64:
                out["screenshot_b64"] = b64
                out["screenshot_bytes"] = size
                out["screenshot_ocr"] = ocr
            else:
                out["screenshot_error"] = size
        else:
            img = mcp.tool("screenshot", {
                "full_screen": True, "format": cfg.get("format", "jpeg"),
                "scale": cfg.get("scale", 0.4),
                "quality": cfg.get("quality", 60)})
            if img["images"]:
                raw = base64.b64decode(img["images"][0])
                STATS["returned_image_bytes"] += len(raw)
                out["screenshot_b64"] = img["images"][0]
                out["screenshot_bytes"] = len(raw)
            else:
                out["screenshot_error"] = " ".join(img["texts"])[:300]
        out["screenshot_seconds"] = round(time.time() - s0, 3)
    STOP["active"] = False
    if stopped():
        out["ok"] = False
        out["stopped_by_physical_click"] = True
        out["stop_info"] = STOP["info"]
    out["ignored_movements"] = STOP["ignored_movements"]
    out["prints_total"] = STATS["captures"]
    out["returned_image_bytes"] = STATS["returned_image_bytes"]
    out["total_seconds"] = round(time.time() - t0, 3)
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP,
                                   socket.TCP_NODELAY, 1)

    def log_message(self, fmt, *args):
        pass

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"ok": True, "morador": True,
                             "version": VERSION,
                             "ocr_tesseract": bool(shutil.which("tesseract")),
                             "cache_entries": len(load_cache()),
                             "click_guard": {
                                 "devices": GUARD["devices"],
                                 "readable": GUARD["readable"],
                                 "error": GUARD["error"],
                                 "stop_only_on_physical_click": True,
                                 "movement_ignored": True},
                             "confirm_local": bool(shutil.which("zenity")),
                             "uinput_click": UINPUT["fd"] is not None,
                             "uinput_error": UINPUT["error"],
                             "uinput_keyboard": UINPUT_KB["fd"] is not None,
                             "uinput_keyboard_error": UINPUT_KB["error"],
                             "keepalive": True})
        else:
            self._json(404, {"ok": False})

    def do_POST(self):
        if self.path != "/task":
            return self._json(404, {"ok": False})
        auth = self.headers.get("Authorization", "")
        expected = "Bearer " + read_token(TOKEN_FILE)
        if not hmac.compare_digest(auth, expected):
            return self._json(401, {"ok": False, "error": "token inválido"})
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "error": "json inválido"})
        with task_lock:
            try:
                self._json(200, run_task(body))
            except Exception as e:
                self._json(500, {"ok": False,
                                 "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    start_guard()
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"morador ouvindo em 127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
