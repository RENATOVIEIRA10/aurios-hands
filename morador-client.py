#!/usr/bin/env python3
"""Cliente do morador local.

Uma chamada só: manda a tarefa inteira, o morador executa local e
devolve resultado e prova. Túnel SSH pela tailnet, porta só em
127.0.0.1 dos dois lados. Um daemon local neste lado segura a
conexao HTTP aberta pelo tunel: abrir canal novo custava cerca de
0,6s por chamada. Socket Unix so do usuario, sem porta nova.

Uso:
  morador health
  morador task <arquivo.json> [prova.jpg]
  morador daemon-stop
"""
import base64
import http.client
import json
import os
import socket
import subprocess
import sys
import time

PORT = int(os.environ.get("MORADOR_CLIENT_PORT", "15210"))
REMOTE_PORT = int(os.environ.get("MORADOR_REMOTE_PORT", "5210"))
NOTEBOOK = os.environ.get("MORADOR_SSH_HOST", "")  # ex: usuario@host
PROXY = os.environ.get("MORADOR_PROXY_COMMAND", "")
KEY = os.path.expanduser("~/.ssh/id_ed25519")
PIDFILE = "/tmp/morador-tunnel.pid"
SOCK = os.environ.get("MORADOR_CLIENT_SOCK", "/tmp/morador-client.sock")
TOKEN_CACHE = "/tmp/morador-token-cache"


def ensure_tunnel():
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
        return
    except OSError:
        pass
    if not NOTEBOOK:
        raise SystemExit("defina MORADOR_SSH_HOST=usuario@host ou abra o tunel voce mesmo")
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
           "-o", "ServerAliveInterval=20", "-o", "StrictHostKeyChecking=yes",
           "-o", "ExitOnForwardFailure=yes"]
    if PROXY:
        cmd += ["-o", f"ProxyCommand={PROXY}"]
    cmd += ["-N", "-L", f"{PORT}:127.0.0.1:{REMOTE_PORT}", NOTEBOOK]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    open(PIDFILE, "w").write(str(p.pid))
    for _ in range(75):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
            return
        except OSError:
            if p.poll() is not None:
                raise SystemExit("túnel pro morador morreu na subida")
            time.sleep(0.2)
    raise SystemExit("túnel pro morador não abriu")


def get_token(refresh=False):
    env = os.environ.get("MORADOR_TOKEN")
    if env:
        return env.strip()
    path = os.path.expanduser(os.environ.get(
        "MORADOR_TOKEN_FILE", "~/.config/morador/token"))
    return open(path).read().strip()


class Daemon:
    """Segura uma conexao HTTP pelo tunel e atende pelo socket Unix."""

    def __init__(self):
        self.conn = None
        self.last_used = 0.0
        self.token = None

    def _connect(self):
        ensure_tunnel()
        self.conn = http.client.HTTPConnection("127.0.0.1", PORT,
                                               timeout=120)
        self.conn.connect()
        self.conn.sock.setsockopt(socket.IPPROTO_TCP,
                                  socket.TCP_NODELAY, 1)
        self.last_used = time.time()

    def _raw(self, method, path, body=None, headers=None):
        self.conn.request(method, path, body, headers or {})
        r = self.conn.getresponse()
        raw = r.read().decode()
        self.last_used = time.time()
        if r.will_close:
            self.conn.close()
            self.conn = None
        return r.status, raw

    def _ensure_fresh(self):
        if self.conn is None:
            self._connect()
            return
        if time.time() - self.last_used > 20:
            try:
                self._raw("GET", "/health")
            except (http.client.HTTPException, OSError):
                self.conn = None
                self._connect()

    def handle(self, req):
        cmd = req.get("cmd")
        if cmd == "stop":
            return {"ok": True, "stop": True}
        try:
            self._ensure_fresh()
            if cmd == "health":
                try:
                    status, raw = self._raw("GET", "/health")
                except (http.client.HTTPException, OSError):
                    self.conn = None
                    self._connect()
                    status, raw = self._raw("GET", "/health")
                return {"status": status, "raw": raw}
            if cmd == "task":
                if self.token is None:
                    self.token = get_token()
                status, raw = self._raw(
                    "POST", "/task", req["body"],
                    {"Authorization": "Bearer " + self.token,
                     "Content-Type": "application/json"})
                if status == 401:
                    self.token = get_token(refresh=True)
                    self._ensure_fresh()
                    status, raw = self._raw(
                        "POST", "/task", req["body"],
                        {"Authorization": "Bearer " + self.token,
                         "Content-Type": "application/json"})
                return {"status": status, "raw": raw}
            return {"error": f"cmd desconhecido: {cmd}"}
        except (http.client.HTTPException, OSError) as e:
            self.conn = None
            # Tarefa pode ter executado e a resposta se perdido.
            # Nao repete: quem chamou decide com o estado na tela.
            return {"error": f"conexao com morador falhou: {e}",
                    "unknown_outcome": cmd == "task"}


def run_daemon():
    try:
        os.unlink(SOCK)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o600)
    srv.listen(4)
    srv.settimeout(1800)
    daemon = Daemon()
    try:
        while True:
            try:
                client, _ = srv.accept()
            except socket.timeout:
                break
            with client:
                data = b""
                while not data.endswith(b"\n"):
                    chunk = client.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                if not data.strip():
                    continue
                resp = daemon.handle(json.loads(data))
                client.sendall((json.dumps(resp) + "\n").encode())
                if resp.get("stop"):
                    break
    finally:
        srv.close()
        try:
            os.unlink(SOCK)
        except OSError:
            pass
    return 0


def daemon_request(req):
    """Fala com o daemon local. None se ele nao subir."""
    for attempt in (1, 2):
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(180)
            s.connect(SOCK)
            s.sendall((json.dumps(req) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
            s.close()
            return json.loads(data) if data.strip() else None
        except (OSError, ValueError):
            if attempt == 2:
                return None
            subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), "_daemon"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            for _ in range(50):
                if os.path.exists(SOCK):
                    break
                time.sleep(0.1)
    return None


def direct_request(cmd, body=None):
    ensure_tunnel()
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=120)
    if cmd == "health":
        conn.request("GET", "/health")
    else:
        conn.request("POST", "/task", body, {
            "Authorization": "Bearer " + get_token(),
            "Content-Type": "application/json"})
    r = conn.getresponse()
    return {"status": r.status, "raw": r.read().decode()}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "health"
    if cmd == "_daemon":
        return run_daemon()
    if cmd == "daemon-stop":
        resp = daemon_request({"cmd": "stop"})
        print(json.dumps(resp or {"ok": False, "error": "sem daemon"}))
        return 0
    if cmd == "health":
        resp = daemon_request({"cmd": "health"}) or direct_request("health")
        if resp.get("error"):
            print(resp["error"])
            return 1
        print(resp["status"], resp["raw"].strip())
        return 0
    if cmd == "task":
        body = open(sys.argv[2]).read()
        t0 = time.time()
        resp = daemon_request({"cmd": "task", "body": body})
        if resp is None:
            resp = direct_request("task", body)
        if resp.get("error"):
            print(json.dumps(resp, indent=1, ensure_ascii=False))
            return 1
        out = json.loads(resp["raw"])
        out["client_seconds"] = round(time.time() - t0, 3)
        for st in out.get("steps", []):
            crop = st.pop("crop_b64", None)
            if crop and len(sys.argv) > 3:
                path = sys.argv[3] + f".crop{st.get('i', 0)}.jpg"
                open(path, "wb").write(base64.b64decode(crop))
                st["crop_saved"] = path
        shot = out.pop("screenshot_b64", None)
        if shot and len(sys.argv) > 3:
            open(sys.argv[3], "wb").write(base64.b64decode(shot))
            out["screenshot_saved"] = sys.argv[3]
        print(json.dumps(out, indent=1, ensure_ascii=False)[:6000])
        return 0 if out.get("ok") else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
