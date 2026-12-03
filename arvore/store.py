"""Friendship Tree storage: an append-only, hash-chained operation log.

The log (data/changes.jsonl) is the ONLY source of truth. The state is always
    fold(apply, log entries in order)
so it can be reconstructed exactly by replaying it. data/tree.json is a convenience snapshot.

Log entry: {seq, t, op, args, prev, hash}; hash = sha256(prev + canonical JSON of the entry
without "hash"). Args are fully explicit (generated ids, merge results included), so replay never
depends on validation logic or randomness.

Safe with several worker processes: every operation takes an flock on the log file and first
catches up on entries written by other workers.

    python3 -m arvore.store --verify   # from the repo root: check chain, replay, compare to snapshot
"""
import fcntl
import hashlib
import json
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ARVORE_DATA_DIR", os.path.join(HERE, "data"))
LOG_FILE = os.path.join(DATA_DIR, "changes.jsonl")
SNAPSHOT = os.path.join(DATA_DIR, "tree.json")
MAX_LEN = 80
GENESIS = "0" * 64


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


# ---------- the store ----------
class Store:
    def __init__(self):
        self.nodes, self.seq, self.hash, self.offset = [], 0, GENESIS, 0

    def _catch_up(self, f):
        """Verify and apply log entries written since we last looked (possibly by other workers)."""
        f.seek(self.offset)
        for line in f:
            if not line.endswith("\n"):
                break
            e = json.loads(line)
            if e["seq"] != self.seq + 1 or e["prev"] != self.hash or e["hash"] != entry_hash(e):
                raise RuntimeError(f"log corrupted at seq {e.get('seq')}")
            self.nodes = apply(self.nodes, e["op"], e["args"])
            self.seq, self.hash = e["seq"], e["hash"]
            self.offset += len(line.encode("utf-8"))

    def _open(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        f = open(LOG_FILE, "a+", encoding="utf-8")
        fcntl.flock(f, fcntl.LOCK_EX)
        self._catch_up(f)
        return f

    def list(self):
        with self._open() as f:
            return self.nodes

    def _commit(self, f, op, args):
        new_nodes = apply(self.nodes, op, args)
        entry = {"seq": self.seq + 1, "t": int(time.time()), "op": op, "args": args, "prev": self.hash}
        entry["hash"] = entry_hash(entry)
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
        f.seek(0, os.SEEK_END)
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
        self.nodes, self.seq, self.hash = new_nodes, entry["seq"], entry["hash"]
        self.offset += len(line.encode("utf-8"))
        tmp = SNAPSHOT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as s:
            json.dump(new_nodes, s, ensure_ascii=False, indent=1)
        os.replace(tmp, SNAPSHOT)
        return new_nodes

    def create(self, body):
        with self._open() as f:
            node = {"id": uuid.uuid4().hex[:12], **clean(body, self.nodes)}
            return self._commit(f, "create", {"node": node})

    def edit(self, node_id, body):
        with self._open() as f:
            node = find(self.nodes, node_id)
            return self._commit(f, "edit", {"id": node["id"], "fields": clean(body, self.nodes, node["id"])})

    def delete(self, node_id):
        with self._open() as f:
            return self._commit(f, "delete", {"id": find(self.nodes, node_id)["id"]})

    def merge(self, first, second):
        with self._open() as f:
            result = merge_result(self.nodes, first, second)
            return self._commit(f, "merge", {"keep": first, "remove": second, "result": result})


store = Store()

if __name__ == "__main__":
    if "--verify" not in sys.argv:
        sys.exit(__doc__)
    s = Store()
    s.list()
    try:
        with open(SNAPSHOT, encoding="utf-8") as fh:
            same = json.load(fh) == s.nodes
    except FileNotFoundError:
        same = not s.nodes
    print(f"chain OK, {s.seq} operations, head {s.hash[:12]}, snapshot {'matches' if same else 'DIFFERS from'} replay")
    sys.exit(0 if same else 1)
