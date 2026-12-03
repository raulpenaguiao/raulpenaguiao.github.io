(() => {
  // Works at /arvoredaamizade, /arvoredaamizade/ and /arvoredaamizade/index.html
  const BASE = location.pathname.replace(/\/?(index\.html)?$/, "/");
  const $ = (id) => document.getElementById(id);
  let nodes = [];
  let editingId = null;
  let mergeMode = false;
  let selected = []; // ids in click order

  async function api(method, path, body) {
    const res = await fetch(BASE + path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "Erro " + res.status);
    return data;
  }

  function showError(msg) {
    $("error").textContent = msg;
    $("error").hidden = !msg;
  }

  async function refresh() {
    try {
      nodes = await api("GET", "api/nodes");
      showError("");
    } catch (e) {
      showError("Could not load the tree: " + e.message);
    }
    render();
  }

  // ---------- rendering (textContent only: user input is never parsed as HTML) ----------
  function nodeEl(n) {
    const d = document.createElement("div");
    d.className = "node" + (n.nameUnknown ? " unknown" : "") + (selected.includes(n.id) ? " selected" : "");
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = n.nameUnknown ? "(name unknown)" : n.name;
    const owner = document.createElement("div");
    owner.className = "owner";
    owner.textContent = n.owner;
    d.append(name, owner);
    if (mergeMode) {
      d.addEventListener("click", () => onNodeClick(n));
    } else {
      const bar = document.createElement("div");
      bar.className = "node-actions";
      bar.append(
        actionBtn("✎ Edit", "Edit this node", () => openModal(n)),
        actionBtn("🗑 Delete", "Delete this node", () => deleteNode(n), "danger")
      );
      d.appendChild(bar);
    }
    return d;
  }

  function actionBtn(text, title, fn, cls) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "small " + (cls || "");
    b.textContent = text;
    b.title = title;
    b.addEventListener("click", (e) => { e.stopPropagation(); fn(); });
    return b;
  }

  async function deleteNode(n) {
    const kids = nodes.filter((x) => x.parentId === n.id).length;
    const parent = nodes.find((x) => x.id === n.parentId);
    const where = parent ? "moved up to “" + label(parent) + "”" : "made roots";
    const msg = "Delete “" + label(n) + "”?" + (kids ? "\n\nIts " + kids + " child node(s) will be " + where + "." : "");
    if (!confirm(msg)) return;
    try {
      nodes = await api("DELETE", "api/nodes/" + n.id);
      showError("");
      render();
    } catch (e) {
      showError(e.message);
    }
  }

  function branch(list, parentId) {
    const kids = list.filter((n) => n.parentId === parentId);
    if (!kids.length) return null;
    const ul = document.createElement("ul");
    for (const k of kids) {
      const li = document.createElement("li");
      li.appendChild(nodeEl(k));
      const sub = branch(list, k.id);
      if (sub) li.appendChild(sub);
      ul.appendChild(li);
    }
    return ul;
  }

  function render() {
    const tree = $("tree");
    tree.replaceChildren();
    tree.className = "tree";
    const root = branch(nodes, null);
    if (root) tree.appendChild(root);
    else {
      const p = document.createElement("p");
      p.className = "empty";
      p.textContent = "The tree is empty. Add the first node!";
      tree.appendChild(p);
    }
    renderMergeBar();
  }

  // ---------- modal ----------
  function descendantIds(id) {
    const out = new Set([id]);
    let grew = true;
    while (grew) {
      grew = false;
      for (const n of nodes) if (n.parentId && out.has(n.parentId) && !out.has(n.id)) { out.add(n.id); grew = true; }
    }
    return out;
  }

  function syncForm() {
    $("f-name").disabled = $("f-unknown").checked;
    $("f-parent").disabled = $("f-noparent").checked;
  }

  function label(n) {
    return (n.nameUnknown ? "(name unknown)" : n.name) + " — " + n.owner;
  }

  function openModal(node) {
    editingId = node ? node.id : null;
    $("modal-title").textContent = node ? "Edit node" : "New node";
    const banned = node ? descendantIds(node.id) : new Set();
    const sel = $("f-parent");
    sel.replaceChildren();
    for (const n of nodes) {
      if (banned.has(n.id)) continue;
      const o = document.createElement("option");
      o.value = n.id;
      o.textContent = label(n);
      sel.appendChild(o);
    }
    $("f-name").value = node && !node.nameUnknown ? node.name : "";
    $("f-unknown").checked = !!(node && node.nameUnknown);
    $("f-owner").value = node ? node.owner : "";
    const noParent = node ? node.parentId === null : nodes.length === 0 || !sel.options.length;
    $("f-noparent").checked = noParent;
    if (node && node.parentId) sel.value = node.parentId;
    $("form-error").hidden = true;
    syncForm();
    $("modal").showModal();
    $("f-name").focus();
  }

  $("f-unknown").addEventListener("change", syncForm);
  $("f-noparent").addEventListener("change", syncForm);
  $("btn-cancel").addEventListener("click", () => $("modal").close());

  $("form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const body = {
      name: $("f-name").value,
      nameUnknown: $("f-unknown").checked,
      owner: $("f-owner").value,
      parentId: $("f-noparent").checked ? null : $("f-parent").value || null,
    };
    try {
      nodes = editingId ? await api("PUT", "api/nodes/" + editingId, body) : await api("POST", "api/nodes", body);
      $("modal").close();
      render();
    } catch (e) {
      $("form-error").textContent = e.message;
      $("form-error").hidden = false;
    }
  });

  // ---------- merge ----------
  function onNodeClick(n) {
    const i = selected.indexOf(n.id);
    if (i >= 0) selected.splice(i, 1);
    else selected = [...selected, n.id].slice(-2);
    render();
  }

  function setMergeMode(on) {
    mergeMode = on;
    document.body.classList.toggle("merging", on);
    selected = [];
    render();
  }

  function renderMergeBar() {
    $("merge-bar").hidden = !mergeMode;
    if (!mergeMode) return;
    const [a, b] = selected.map((id) => nodes.find((n) => n.id === id));
    $("btn-merge-ok").disabled = selected.length !== 2;
    $("merge-msg").textContent =
      selected.length < 2
        ? `Select two nodes to merge (${selected.length}/2)`
        : `Merge “${label(a)}” and “${label(b)}” into one node owned by “${a.owner === b.owner ? a.owner : a.owner + " & " + b.owner}”? You can edit it afterwards.`;
  }

  $("btn-merge").addEventListener("click", () => setMergeMode(true));
  $("btn-merge-cancel").addEventListener("click", () => setMergeMode(false));
  $("btn-merge-ok").addEventListener("click", async () => {
    try {
      nodes = await api("POST", "api/merge", { first: selected[0], second: selected[1] });
      showError("");
      setMergeMode(false);
    } catch (e) {
      showError(e.message);
    }
  });

  $("btn-add").addEventListener("click", () => openModal(null));
  refresh();
})();
