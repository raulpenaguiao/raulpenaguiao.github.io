#!/usr/bin/env python3
"""Friendship Tree - tiny dependency-free server.

Serves the static page and a JSON API. The ONLY source of truth is the
append-only, hash-chained operation log (data/changes.jsonl); data/tree.json is
just a convenience snapshot. The current state is always
    fold(apply, log entries in order)
so it can be reconstructed exactly by replaying the log.

    python3 server.py [port]     # serve on 127.0.0.1 (default 8002)
    python3 server.py --verify   # check the hash chain, replay, compare to snapshot

API (JSON), relative to /arvoredaamizade/:
    GET    api/nodes          list nodes
    POST   api/nodes          create
    PUT    api/nodes/<id>     edit
    DELETE api/nodes/<id>     delete (children move to the deleted node's parent)
    POST   api/merge          {"first": id, "second": id}

Node: {id, name, nameUnknown, owner, parentId (null = no known parent)}

Log entry: {seq, t, op, args, prev, hash}; hash = sha256(prev + canonical JSON of
the entry without "hash"). Args are fully explicit (generated ids and merge
results included), so replay never depends on server logic or on randomness.
"""
import hashlib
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
SNAPSHOT = os.path.join(DATA_DIR, "tree.json")
LOG_FILE = os.path.join(DATA_DIR, "changes.jsonl")
STATIC = {"": "index.html", "index.html": "index.html", "style.css": "style.css", "app.js": "app.js"}
TYPES = {".html": "text/html", ".css": "text/css", ".js": "application/javascript"}
MAX_BODY = 8 * 1024
MAX_LEN = 80
GENESIS = "0" * 64
LOCK = threading.Lock()
STATE = {"nodes": [], "seq": 0, "hash": GENESIS}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


# ---------- pure state transitions (used live AND on replay) ----------
def apply(nodes, op, a):
    nodes = [dict(n) for n in nodes]
    if op == "create":
        nodes.append(dict(a["node"]))
    elif op == "edit":
        next(n for n in nodes if n["id"] == a["id"]).update(a["fields"])
    elif op == "delete":
        gone = next(n for n in nodes if n["id"] == a["id"])
        for n in nodes:
            if n["parentId"] == a["id"]:
                n["parentId"] = gone["parentId"]
        nodes = [n for n in nodes if n["id"] != a["id"]]
    elif op == "merge":
        for n in nodes:
            if n["parentId"] == a["remove"]:
                n["parentId"] = a["keep"]
        next(n for n in nodes if n["id"] == a["keep"]).update(a["result"])
        nodes = [n for n in nodes if n["id"] != a["remove"]]
    else:
        raise ValueError("unknown op " + op)
    return nodes


def entry_hash(entry):
    body = {k: v for k, v in entry.items() if k != "hash"}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((entry["prev"] + canon).encode()).hexdigest()


def replay():
    """Verify the chain and rebuild the state from the log. Raises on tampering."""
    state = {"nodes": [], "seq": 0, "hash": GENESIS}
    try:
        f = open(LOG_FILE, encoding="utf-8")
    except FileNotFoundError:
        return state
    with f:
        for line in f:
            e = json.loads(line)
            if e["seq"] != state["seq"] + 1 or e["prev"] != state["hash"] or e["hash"] != entry_hash(e):
                raise RuntimeError(f"log corrupted at seq {e.get('seq')}")
            state["nodes"] = apply(state["nodes"], e["op"], e["args"])
            state["seq"], state["hash"] = e["seq"], e["hash"]
    return state


def commit(op, args):
    """Append the entry to the log (fsync) and only then update the in-memory state."""
    new_nodes = apply(STATE["nodes"], op, args)
    entry = {"seq": STATE["seq"] + 1, "t": int(time.time()), "op": op, "args": args, "prev": STATE["hash"]}
    entry["hash"] = entry_hash(entry)
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    STATE.update(nodes=new_nodes, seq=entry["seq"], hash=entry["hash"])
    tmp = SNAPSHOT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(new_nodes, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SNAPSHOT)


# ---------- validation ----------
def descendants(nodes, node_id):
    out, stack = set(), [node_id]
    while stack:
        cur = stack.pop()
        for n in nodes:
            if n["parentId"] == cur and n["id"] not in out:
                out.add(n["id"])
                stack.append(n["id"])
    return out


def find(nodes, node_id):
    n = next((n for n in nodes if n["id"] == node_id), None)
    if not n:
        raise ApiError(404, "Node not found.")
    return n


def clean(body, nodes, self_id=None):
    if not isinstance(body, dict):
        raise ApiError(400, "Invalid request.")
    unknown = bool(body.get("nameUnknown"))
    name = str(body.get("name") or "").strip()[:MAX_LEN]
    owner = str(body.get("owner") or "").strip()[:MAX_LEN]
    if not owner:
        raise ApiError(400, "The owner's name is required.")
    if unknown:
        name = ""
    elif not name:
        raise ApiError(400, "Enter the plant's name or tick “name unknown”.")
    parent = body.get("parentId") or None
    if parent is not None:
        if not any(n["id"] == parent for n in nodes):
            raise ApiError(400, "The chosen parent does not exist.")
        if self_id and (parent == self_id or parent in descendants(nodes, self_id)):
            raise ApiError(400, "A plant cannot descend from itself.")
    return {"name": name, "nameUnknown": unknown, "owner": owner, "parentId": parent}


def merge_result(nodes, first_id, second_id):
    if first_id == second_id:
        raise ApiError(400, "Pick two different nodes.")
    a, b = find(nodes, first_id), find(nodes, second_id)
    if b["id"] in descendants(nodes, a["id"]) or a["id"] in descendants(nodes, b["id"]):
        raise ApiError(400, "Cannot merge a node with one of its own descendants.")
    owners = [a["owner"]] if a["owner"] == b["owner"] else [a["owner"], b["owner"]]
    owner = " & ".join(owners)[:MAX_LEN]
    if a["nameUnknown"] and b["nameUnknown"]:
        name, unknown = "", True
    elif a["nameUnknown"] or b["nameUnknown"] or a["name"] == b["name"]:
        name, unknown = (b if a["nameUnknown"] else a)["name"], False
    else:
        name, unknown = (a["name"] + " & " + b["name"])[:MAX_LEN], False
    return {"name": name, "nameUnknown": unknown, "owner": owner, "parentId": a["parentId"] or b["parentId"]}


class Handler(BaseHTTPRequestHandler):
    server_version = "Arvore/2.0"

    def send_json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        m = re.match(r"^(?:/arvoredaamizade)?/(.*)$", self.path.split("?", 1)[0])
        return m.group(1) if m else None

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ApiError(413, "Request too large.")
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise ApiError(400, "Invalid JSON.")

    def handle_api(self, method):
        path = self.route() or ""
        try:
            body = self.read_body() if method in ("POST", "PUT") else {}
            with LOCK:
                nodes = STATE["nodes"]
                if method == "GET" and path == "api/nodes":
                    return self.send_json(200, nodes)
                if method == "POST" and path == "api/nodes":
                    commit("create", {"node": {"id": uuid.uuid4().hex[:12], **clean(body, nodes)}})
                    return self.send_json(201, STATE["nodes"])
                m = re.match(r"^api/nodes/([0-9a-f]+)$", path)
                if m and method == "PUT":
                    node = find(nodes, m.group(1))
                    commit("edit", {"id": node["id"], "fields": clean(body, nodes, node["id"])})
                    return self.send_json(200, STATE["nodes"])
                if m and method == "DELETE":
                    commit("delete", {"id": find(nodes, m.group(1))["id"]})
                    return self.send_json(200, STATE["nodes"])
                if method == "POST" and path == "api/merge":
                    first, second = body.get("first"), body.get("second")
                    result = merge_result(nodes, first, second)
                    commit("merge", {"keep": first, "remove": second, "result": result})
                    return self.send_json(200, STATE["nodes"])
            raise ApiError(404, "Not found.")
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
            return self.send_json(404, {"error": "Not found."})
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

    def do_DELETE(self):
        self.handle_api("DELETE")


if __name__ == "__main__":
    state = replay()  # refuses to start if the log has been tampered with
    if "--verify" in sys.argv:
        try:
            with open(SNAPSHOT, encoding="utf-8") as f:
                same = json.load(f) == state["nodes"]
        except FileNotFoundError:
            same = not state["nodes"]
        print(f"chain OK, {state['seq']} operations, head {state['hash'][:12]}, "
              f"snapshot {'matches' if same else 'DIFFERS from'} replay")
        sys.exit(0 if same else 1)
    STATE.update(state)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8002
    print(f"Friendship Tree on http://127.0.0.1:{port}/arvoredaamizade/ ({state['seq']} ops loaded)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
