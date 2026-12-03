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
      showError("Não foi possível carregar a árvore: " + e.message);
    }
    render();
  }

  // ---------- rendering (textContent only: user input is never parsed as HTML) ----------
  function nodeEl(n) {
    const d = document.createElement("div");
    d.className = "node" + (n.nameUnknown ? " unknown" : "") + (selected.includes(n.id) ? " selected" : "");
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = n.nameUnknown ? "(nome desconhecido)" : n.name;
    const owner = document.createElement("div");
    owner.className = "owner";
    owner.textContent = n.owner;
    d.append(name, owner);
    d.addEventListener("click", () => onNodeClick(n));
    return d;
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
      p.textContent = "A árvore ainda está vazia. Adicione o primeiro nó!";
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
    return (n.nameUnknown ? "(nome desconhecido)" : n.name) + " — " + n.owner;
  }

  function openModal(node) {
    editingId = node ? node.id : null;
    $("modal-title").textContent = node ? "Editar nó" : "Novo nó";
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
    if (!mergeMode) return openModal(n);
    const i = selected.indexOf(n.id);
    if (i >= 0) selected.splice(i, 1);
    else selected = [...selected, n.id].slice(-2);
    render();
  }

  function setMergeMode(on) {
    mergeMode = on;
    selected = [];
    render();
  }

  function renderMergeBar() {
    $("merge-bar").hidden = !mergeMode;
    if (!mergeMode) return;
    const [a, b] = selected.map((id) => nodes.find((n) => n.id === id));
    $("btn-merge-ok").disabled = selected.length !== 2;
    $("btn-swap").hidden = selected.length !== 2;
    $("merge-msg").textContent =
      selected.length < 2
        ? `Selecione dois nós para juntar (${selected.length}/2)`
        : `Juntar «${label(b)}» em «${label(a)}»? (o primeiro selecionado fica)`;
  }

  $("btn-merge").addEventListener("click", () => setMergeMode(true));
  $("btn-merge-cancel").addEventListener("click", () => setMergeMode(false));
  $("btn-swap").addEventListener("click", () => { selected.reverse(); render(); });
  $("btn-merge-ok").addEventListener("click", async () => {
    try {
      nodes = await api("POST", "api/merge", { keep: selected[0], remove: selected[1] });
      showError("");
      setMergeMode(false);
    } catch (e) {
      showError(e.message);
    }
  });

  $("btn-add").addEventListener("click", () => openModal(null));
  refresh();
})();
