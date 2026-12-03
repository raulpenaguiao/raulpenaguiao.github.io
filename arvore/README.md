# Friendship Tree (Árvore da Amizade)

Public, editable genealogy tree of a plant passed between people, served at
`penaguiao.phd/arvoredaamizade`. Anyone can add, edit, delete and merge nodes (no login).

- Merge: select two nodes -> one node with owners joined as `A & B` (plant names joined the same
  way only if both are known and different), children of both, parent of the first that has one.
  Edit it afterwards if needed.
- Delete: children move to the deleted node's parent, or become roots if it had none.

## Data and audit log
`data/changes.jsonl` is the source of truth: an append-only, hash-chained log. Each line is
`{seq, t, op, args, prev, hash}` with `hash = sha256(prev + canonical JSON of the entry)`. Args are fully
explicit (generated ids, merge results), so the exact state is `fold(apply, log)`.
`data/tree.json` is only a snapshot.

    python3 server.py --verify     # verify chain, replay the log, compare with tree.json

The server replays the log on startup and refuses to start if the chain is broken. Back up `changes.jsonl`.

## How it is wired
Everything for this endpoint lives in this folder; the Flask app in `build.py` only does
`app.register_blueprint(arvore.routes.bp)`.

- `routes.py`: Flask blueprint at `/arvoredaamizade` (page, static files, JSON API)
- `store.py`: validation, operations and the hash-chained log (no Flask dependency)
- `index.html`, `style.css`, `app.js`: the page

API (relative to `/arvoredaamizade/`): `GET|POST api/nodes`, `PUT|DELETE api/nodes/<id>`, `POST api/merge`
(`{"first": id, "second": id}`).

## Run locally
    flask --app build run -p 8002     # http://127.0.0.1:8002/arvoredaamizade/

## Deploy
The `frontendrelease` workflow only checks files out; it does not restart the Flask app.
After a release that changes `.py` files, restart the process that runs `build.py`.
Set `ARVORE_DATA_DIR` to a folder outside the checkout (the deploy runs `git clean`), writable by the
user running Flask, e.g. `/var/lib/arvoredaamizade`. The web server must route `/arvoredaamizade`
to the Flask app. Several workers are fine: the store locks the log and catches up on every request.
