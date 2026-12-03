# Árvore da Amizade

Public, editable genealogy tree of a plant passed between people (`penaguiao.phd/arvoredaamizade`).
Anyone can add, edit and merge nodes. No login, so every change is appended to `data/changes.jsonl`
and the tree lives in `data/tree.json` (both git-ignored; back them up).

## Run locally
    python3 server.py 8002      # then open http://127.0.0.1:8002/arvoredaamizade/

No dependencies (Python 3 stdlib only).

## Deploy (one-time setup on the VPS)
The existing `frontendrelease` workflow only checks out the repo, so the API process must be run separately:

1. systemd unit, e.g. `/etc/systemd/system/arvore.service`:
       [Service]
       WorkingDirectory=/var/webserver/personalwebpage/raulpenaguiao.github.io/arvoredaamizade
       Environment=ARVORE_DATA_DIR=/var/lib/arvoredaamizade
       ExecStart=/usr/bin/python3 server.py 8002
       Restart=always
       User=<non-root user>
2. Reverse proxy (nginx) inside the `penaguiao.phd` server block:
       location /arvoredaamizade/ { proxy_pass http://127.0.0.1:8002; }
       location = /arvoredaamizade { return 301 /arvoredaamizade/; }
3. `systemctl restart arvore` after each release if `server.py` changed.

Keeping `ARVORE_DATA_DIR` outside the checkout stops `git clean` in the deploy from deleting the data.
