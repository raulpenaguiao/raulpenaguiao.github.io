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

## Run locally
    python3 server.py 8002         # http://127.0.0.1:8002/arvoredaamizade/

Python 3 standard library only.

## VPS setup (one-time)
The `frontendrelease` workflow only checks the repo out; it does not run or restart the server.

1. Data directory outside the checkout (the deploy runs `git clean`):

       sudo useradd --system --home /var/lib/arvoredaamizade arvore
       sudo mkdir -p /var/lib/arvoredaamizade && sudo chown arvore: /var/lib/arvoredaamizade

2. `/etc/systemd/system/arvore.service`:

       [Unit]
       Description=Friendship Tree
       After=network.target
       [Service]
       User=arvore
       WorkingDirectory=/var/webserver/personalwebpage/raulpenaguiao.github.io/arvoredaamizade
       Environment=ARVORE_DATA_DIR=/var/lib/arvoredaamizade
       ExecStart=/usr/bin/python3 server.py 8002
       Restart=always
       [Install]
       WantedBy=multi-user.target

       sudo systemctl daemon-reload && sudo systemctl enable --now arvore

3. nginx, inside the `penaguiao.phd` server block (then `sudo nginx -t && sudo systemctl reload nginx`):

       location = /arvoredaamizade { return 301 /arvoredaamizade/; }
       location /arvoredaamizade/ {
           proxy_pass http://127.0.0.1:8002;
           client_max_body_size 16k;
       }

4. After each release that changes `server.py`: `sudo systemctl restart arvore`.
   Static-only changes need no restart (the server reads the files on each request).
