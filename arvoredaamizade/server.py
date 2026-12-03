#!/usr/bin/env python3
"""Árvore da Amizade - tiny dependency-free server.

Serves the static page and a JSON API that stores the tree in data/tree.json.

    python3 server.py [port]          # default 8002, binds to 127.0.0.1

API (all JSON), relative to /arvoredaamizade/:
    GET  api/nodes                list all nodes
    POST api/nodes                create a node
    PUT  api/nodes/<id>           edit a node
    POST api/merge                {"keep": id, "remove": id}

Node: {id, name, nameUnknown, owner, parentId (null = no known parent)}
"""
import json
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ARVORE_DATA_DIR", os.path.join(HERE, "data"))
DATA_FILE = os.path.join(DATA_DIR, "tree.json")
LOG_FILE = os.path.join(DATA_DIR, "changes.jsonl")
STATIC = {"": "index.html", "index.html": "index.html", "style.css": "style.css", "app.js": "app.js"}
TYPES = {".html": "text/html", ".css": "text/css", ".js": "application/javascript"}
MAX_BODY = 8 * 1024
MAX_LEN = 80
LOCK = threading.Lock()


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def load():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def save(nodes, action):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(nodes, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_FILE)
    with open(LOG_FILE, "a", encoding="utf-8") as f:  # audit trail, since anyone can edit
        f.write(json.dumps({"t": int(time.time()), **action}, ensure_ascii=False) + "\n")


def descendants(nodes, node_id):
    out, stack = set(), [node_id]
    while stack:
        cur = stack.pop()
        for n in nodes:
            if n["parentId"] == cur and n["id"] not in out:
                out.add(n["id"])
                stack.append(n["id"])
    return out


def clean(body, nodes, self_id=None):
    if not isinstance(body, dict):
        raise ApiError(400, "Pedido inválido.")
    unknown = bool(body.get("nameUnknown"))
    name = str(body.get("name") or "").strip()[:MAX_LEN]
    owner = str(body.get("owner") or "").strip()[:MAX_LEN]
    if not owner:
        raise ApiError(400, "O nome do dono é obrigatório.")
    if unknown:
        name = ""
    elif not name:
        raise ApiError(400, "Indique o nome da planta ou marque «nome desconhecido».")
    parent = body.get("parentId")
    if parent in ("", False):
        parent = None
    if parent is not None:
        if not any(n["id"] == parent for n in nodes):
            raise ApiError(400, "O pai escolhido não existe.")
        if self_id and (parent == self_id or parent in descendants(nodes, self_id)):
            raise ApiError(400, "Uma planta não pode descender de si própria.")
    return {"name": name, "nameUnknown": unknown, "owner": owner, "parentId": parent}


def merge(nodes, keep_id, remove_id):
    by_id = {n["id"]: n for n in nodes}
    if keep_id == remove_id or keep_id not in by_id or remove_id not in by_id:
        raise ApiError(400, "Escolha dois nós diferentes.")
    if remove_id in descendants(nodes, keep_id) or keep_id in descendants(nodes, remove_id):
        raise ApiError(400, "Não é possível juntar um nó com um seu descendente.")
    keep, gone = by_id[keep_id], by_id[remove_id]
    if keep["nameUnknown"] and not gone["nameUnknown"]:
        keep["name"], keep["nameUnknown"] = gone["name"], False
    if keep["parentId"] is None:
        keep["parentId"] = gone["parentId"]
    for n in nodes:
        if n["parentId"] == remove_id:
            n["parentId"] = keep_id
    return [n for n in nodes if n["id"] != remove_id]


class Handler(BaseHTTPRequestHandler):
    server_version = "Arvore/1.0"

    def send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        path = self.path.split("?", 1)[0]
        m = re.match(r"^(?:/arvoredaamizade)?/(.*)$", path)
        return m.group(1) if m else None

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ApiError(413, "Pedido demasiado grande.")
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise ApiError(400, "JSON inválido.")

    def handle_api(self, method):
        path = self.route()
        try:
            if method == "GET" and path == "api/nodes":
                return self.send_json(200, load())
            body = self.read_body()
            with LOCK:
                nodes = load()
                if method == "POST" and path == "api/nodes":
                    node = {"id": uuid.uuid4().hex[:12], **clean(body, nodes)}
                    nodes.append(node)
                    save(nodes, {"op": "create", "node": node})
                    return self.send_json(201, nodes)
                m = re.match(r"^api/nodes/([0-9a-f]+)$", path or "")
                if method == "PUT" and m:
                    node = next((n for n in nodes if n["id"] == m.group(1)), None)
                    if not node:
                        raise ApiError(404, "Nó não encontrado.")
                    node.update(clean(body, nodes, node["id"]))
                    save(nodes, {"op": "edit", "node": node})
                    return self.send_json(200, nodes)
                if method == "POST" and path == "api/merge":
                    nodes = merge(nodes, body.get("keep"), body.get("remove"))
                    save(nodes, {"op": "merge", "keep": body.get("keep"), "remove": body.get("remove")})
                    return self.send_json(200, nodes)
            raise ApiError(404, "Não encontrado.")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/arvoredaamizade":
            self.send_response(301)
            self.send_header("Location", "/arvoredaamizade/")
            self.end_headers()
            return
        path = self.route()
        if path is not None and path.startswith("api/"):
            return self.handle_api("GET")
        name = STATIC.get(path or "")
        if not name:
            return self.send_json(404, {"error": "Não encontrado."})
        with open(os.path.join(HERE, name), "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", TYPES[os.path.splitext(name)[1]] + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self.handle_api("POST")

    def do_PUT(self):
        self.handle_api("PUT")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8002
    print(f"Árvore da Amizade on http://127.0.0.1:{port}/arvoredaamizade/")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
