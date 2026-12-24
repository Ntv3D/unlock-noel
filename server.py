#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Serveur local de synchronisation - Escape game Noël (Le Grinch).

Lancer :   python3 server.py [port]          (Python 3.7+, aucune dépendance)
iPad :     http://<IP-de-ce-Mac>:8000/ipad.html
iPhone :   http://<IP-de-ce-Mac>:8000/index.html   (ou via le réglage serveur de l'app)
"""
import json
import os
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
GAME_SECONDS = 60 * 60          # 60:00
PENALTY_SECONDS = 5 * 60        # une pénalité consomme 5 minutes
MAX_ACT = 6                     # 5 actes + Victoire
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}
# Réponses acceptées par l'app iPhone.  TODO : compléter Code 1 et Code 4.
# Codes 1 et 4 : valeurs proposées, à valider par l'auteur du jeu.
VALID_CODES = {
    "2708": "Code 1 - armoire à poudre magique",
    "1225": "Code 2 - tableau de bord du traîneau",
    "4820": "Code 3 - boussole du téléphérique",
    "1912": "Code 4 - porte blindée de la caverne",
}
# Épreuve de l'iPad cochée automatiquement quand un code est validé.
CODE_PUZZLE = {"2708": "p5", "1225": "p6", "4820": "p18", "1912": "p22"}
# Combinaisons bleu + rouge (ensemble non ordonné) -> carte résultante.
VALID_COMBINATIONS = {
    frozenset(("12", "23")): "35",
    frozenset(("41", "19")): "60",
}
# Épreuve cochée automatiquement quand la combinaison réussit.
COMBO_PUZZLE = {"35": "p10", "60": "p12"}

lock = threading.Lock()


def fresh_state():
    return {
        "act": 1, "base": 0.0, "started": None, "penalties": 0,
        "revealed": [], "solved": [], "requests": [], "req_seq": 0,
        "log": [], "result": None, "stars": 0, "version": 0,
    }


state = fresh_state()


def _elapsed(s, now):
    e = s["base"]
    if s["started"] is not None:
        e += now - s["started"]
    return e


def _remaining(s, now):
    return GAME_SECONDS - _elapsed(s, now) - s["penalties"] * PENALTY_SECONDS


def _touch(s, msg=None):
    s["version"] += 1
    if msg:
        s["log"].append(msg)
        del s["log"][:-30]


def _stars(remaining, penalties):
    if remaining >= 1200 and penalties == 0:
        return 3
    if remaining >= 600 or penalties <= 1:
        return 2
    return 1


def snapshot():
    """État renvoyé aux appareils. Doit être appelé sous verrou."""
    now = time.time()
    s = state
    remaining = _remaining(s, now)
    if s["result"] is None and remaining <= 0:
        s["base"] = GAME_SECONDS - s["penalties"] * PENALTY_SECONDS
        s["started"] = None
        s["result"] = "lose"
        _touch(s, "Temps écoulé : défaite")
        remaining = 0
    return {
        "act": s["act"],
        "running": s["started"] is not None and s["result"] is None,
        "remaining": max(0.0, round(remaining, 2)),
        "penalties": s["penalties"],
        "revealed": list(s["revealed"]),
        "solved": list(s["solved"]),
        "requests": list(s["requests"]),
        "log": list(s["log"][-8:]),
        "result": s["result"],
        "stars": s["stars"],
        "version": s["version"],
        "server_time": now,
    }


def apply_action(a):
    global state
    now = time.time()
    typ = a.get("type")
    with lock:
        s = state
        if typ == "start" and s["result"] is None and s["started"] is None:
            s["started"] = now
            _touch(s, "Chrono lancé")
        elif typ == "pause" and s["started"] is not None:
            s["base"] += now - s["started"]
            s["started"] = None
            _touch(s, "Pause")
        elif typ == "reset":
            state = fresh_state()
            state["version"] = 1
            state["log"].append("Nouvelle partie")
        elif typ == "act":
            s["act"] = max(1, min(MAX_ACT, int(a.get("n", 1))))
            _touch(s, "Acte %d" % s["act"])
        elif typ == "penalty" and s["result"] is None:
            s["penalties"] += 1
            _touch(s, "Pénalité : +5:00")
        elif typ == "reveal":
            c = str(a.get("card", ""))
            if c and c not in s["revealed"]:
                s["revealed"].append(c)
                _touch(s)
        elif typ == "hide":
            c = str(a.get("card", ""))
            if c in s["revealed"]:
                s["revealed"].remove(c)
                _touch(s)
        elif typ == "solve":
            p = str(a.get("id", ""))
            if p and p not in s["solved"]:
                s["solved"].append(p)
                _touch(s, "Épreuve %s résolue" % p)
        elif typ == "request":
            s["req_seq"] += 1
            s["requests"].append({"id": s["req_seq"], "kind": str(a.get("kind", "")),
                                  "card": str(a.get("card", ""))})
            del s["requests"][:-10]
            _touch(s, "Demande : %s carte %s" % (a.get("kind"), a.get("card")))
        elif typ == "dismiss":
            rid = int(a.get("id", -1))
            s["requests"] = [r for r in s["requests"] if r["id"] != rid]
            _touch(s)
        elif typ == "code":
            val = str(a.get("value", "")).strip()
            if val in VALID_CODES and s["result"] is None:
                pid = CODE_PUZZLE.get(val)
                if pid and pid not in s["solved"]:
                    s["solved"].append(pid)
                _touch(s, "Code validé : " + VALID_CODES[val])
                return {"ok": True, "state": snapshot()}
            if s["result"] is None:
                s["penalties"] += 1
                _touch(s, "Mauvais code : pénalité +5:00")
        elif typ == "combine" and s["result"] is None:
            pair = frozenset((str(a.get("a", "")).strip(), str(a.get("b", "")).strip()))
            res = VALID_COMBINATIONS.get(pair)
            if res:
                if res not in s["revealed"]:
                    s["revealed"].append(res)
                pid = COMBO_PUZZLE.get(res)
                if pid and pid not in s["solved"]:
                    s["solved"].append(pid)
                _touch(s, "Combinaison réussie : carte %s" % res)
                return {"ok": True, "result": res, "state": snapshot()}
            s["penalties"] += 1
            _touch(s, "Addition fausse : pénalité +5:00")
            return {"ok": False, "state": snapshot()}
        elif typ == "win" and s["result"] is None:
            rem = _remaining(s, now)
            s["base"] = _elapsed(s, now)
            s["started"] = None
            s["result"] = "win"
            s["stars"] = _stars(rem, s["penalties"])
            _touch(s, "Victoire !")
        elif typ == "lose" and s["result"] is None:
            s["base"] = _elapsed(s, now)
            s["started"] = None
            s["result"] = "lose"
            _touch(s, "Défaite")
        return {"ok": False if typ == "code" else True, "state": snapshot()}


def local_ip():
    try:
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sk.connect(("8.8.8.8", 80))
        ip = sk.getsockname()[0]
        sk.close()
        return ip
    except OSError:
        return "127.0.0.1"


class Handler(BaseHTTPRequestHandler):
    server_version = "EscapeNoel/1.0"

    def log_message(self, fmt, *args):
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            with lock:
                snap = snapshot()
            return self._json(200, snap)
        if path in ("", "/"):
            path = "/ipad.html"
        name = os.path.basename(path)          # pas de traversée de dossiers
        ext = os.path.splitext(name)[1].lower()
        full = os.path.join(HERE, name)
        if ext in CONTENT_TYPES and os.path.isfile(full):
            with open(full, "rb") as f:
                return self._send(200, f.read(), CONTENT_TYPES[ext])
        self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if urlparse(self.path).path != "/api/action":
            return self._send(404, b"Not found", "text/plain; charset=utf-8")
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"ok": False, "error": "JSON invalide"})
        self._json(200, apply_action(data))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    ip = local_ip()
    print("Escape Noël - serveur démarré")
    print("  iPad   : http://%s:%d/ipad.html" % (ip, port))
    print("  iPhone : http://%s:%d/index.html" % (ip, port))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.")


if __name__ == "__main__":
    main()
