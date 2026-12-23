// Shared projects (Labs, prototype; shared_projects.py,
// docs/features/shared_projects.md): cards for the projects a group shares,
// from the Agenda the group runs, among this board's own. Read-only for now.
//
// Everything that arrives here was written by other people, so it's only
// ever put on the page as text (el() makes text nodes), never as HTML.
(function () {
  'use strict';
  const h = (...a) => el(...a);
  let data = { connected: false, projects: [] };
  let on = false;
  let busy = false;
  let problem = '';

  async function load(enabled) {
    on = !!enabled;
    if (on) {
      try { data = await api('GET', '/api/shared/board'); } catch { /* keep what's shown */ }
    } else {
      data = { connected: false, projects: [] };
    }
    drawSettings();
  }

  // ---- People ------------------------------------------------------------

  const COLORS = ['#a35b4c', '#4a7a9b', '#5d8a4a', '#8a63a8', '#a8762a', '#3f8582', '#a34f77'];
  const same = (a, b) => (a || '').trim().toLowerCase() === (b || '').trim().toLowerCase();

  function person(name, members) {
    const at = (members || []).findIndex(m => same(m.name, name));
    const color = at < 0 ? '#77746c' : COLORS[at % COLORS.length];
    const letters = name.trim().split(/\s+/).map(w => [...w][0] || '').slice(0, 2).join('').toUpperCase();
    return h('span', { class: 'shared-person', style: `background:${color}`, title: name, 'aria-hidden': 'true' }, [letters || '?']);
  }

  const isMe = name => !!data.me && same(name, data.me.name);

  // ---- Cards -------------------------------------------------------------

  /** This row's shared cards, after the board's own. A project nobody has
   *  placed sits in the first row. Returns how many it added. */
  function addCards(track, category) {
    const first = CATEGORY_ORDER[0];
    let added = 0;
    for (const p of data.projects) {
      const row = CATEGORY_ORDER.includes(p.row) ? p.row : first;
      if (row === category) { track.appendChild(card(p)); added += 1; }
    }
    return added;
  }

  function tree(todos) {
    const byId = new Map(todos.map(t => [t.stable_id, { ...t, children: [] }]));
    const roots = [];
    for (const t of byId.values()) {
      const parent = t.parent && byId.get(t.parent);
      if (parent) parent.children.push(t); else roots.push(t);
    }
    return roots;
  }

  function fold(kind, key, label, set, save, openWhenIn, list) {
    const open = set.has(key) === openWhenIn;
    return [
      h('button', { class: `${kind}-toggle ${open ? 'open' : ''}`, type: 'button', 'aria-expanded': String(open),
        onclick: () => { if (set.has(key)) set.delete(key); else set.add(key); save(); render(); } },
        [h('span', { class: 'chev' }, ['›']), h('span', {}, [label])]),
      h('div', { class: `${kind}-list ${open ? 'open' : ''}` }, list),
    ];
  }

  function card(p) {
    const roots = tree(p.todos);
    const elsewhere = t => t.owner && !isMe(t.owner);
    const main = roots.filter(t => !t.for_later && !elsewhere(t));
    const others = roots.filter(t => !t.for_later && elsewhere(t));
    const later = roots.filter(t => t.for_later);
    const due = p.todos.filter(t => t.deadline && !t.completed).map(t => t.deadline).sort()[0];
    const d = due ? fmtDeadline(due) : null;
    const key = 'shared:' + p.stable_id;
    const about = h('button', { class: 'card-ctx-btn', type: 'button', title: 'About this project',
      'aria-label': 'About this project', onclick: () => openProject(p) });
    about.appendChild(svgIcon(ICONS.note));
    const names = p.members.map(m => m.name).join(', ');
    return h('div', { class: 'card shared-card', dataset: { sharedId: p.stable_id } }, [
      h('div', { class: 'card-header' }, [
        h('div', { class: 'card-title' }, [p.name]),
        h('div', { class: 'card-deadline-row' }, [
          h('div', { class: `card-deadline ${d ? d.cls : 'card-deadline-blank'}` }, [d ? d.text : 'no deadline'])]),
        h('div', { class: 'card-header-btns' }, [about]),
        h('div', { class: 'shared-meta' }, [
          h('span', { class: 'shared-tag' }, ['Shared']),
          h('span', { class: 'shared-people', role: 'img', 'aria-label': `Members: ${names}`, title: names },
            p.members.map(m => person(m.name, p.members))),
        ]),
      ]),
      data.error ? h('div', { class: 'shared-problem', role: 'status' }, [`${data.error} Showing what it last sent.`]) : null,
      h('div', { class: 'todos' }, main.length ? main.map(t => todo(t, p))
        : [h('div', { class: 'shared-empty' }, ['Nothing for you here right now.'])]),
      ...(others.length ? fold('others', key, `Others… (${others.length})`, state.othersClosed, saveClosedOthers, false,
        others.map(t => todo(t, p))) : []),
      ...(later.length ? fold('followups', key, `Later… (${later.length})`, state.laterOpen, saveOpenLater, true,
        later.map(t => todo(t, p))) : []),
    ]);
  }

  function status(t) {
    if (t.completed) return ['completed', 'Done'];
    if (t.in_progress) return ['in-progress', 'In progress'];
    if (t.awaiting_review) return ['awaiting-review', 'Ready for review'];
    if (t.is_blocker) return ['blocker', 'Blocked'];
    return ['', 'Open'];
  }

  function todo(t, p) {
    const theirs = t.owner && !isMe(t.owner);
    const [cls, said] = status(t);
    const check = h('input', { class: 'todo-check', type: 'checkbox', tabindex: '-1', 'aria-label': said, disabled: true });
    check.checked = t.completed;
    const d = t.deadline ? fmtDeadline(t.deadline) : null;
    const facts = [
      isMe(t.owner) ? h('span', { class: 'shared-mine' }, ['You']) : null,
      d ? h('span', { class: t.completed ? '' : d.cls }, ['Due ' + d.text]) : null,
      t.notes.length ? h('span', {}, [`${t.notes.length} note${t.notes.length === 1 ? '' : 's'}`]) : null,
    ];
    return h('div', { class: `todo ${cls} ${theirs ? 'owned' : ''}`, dataset: { sharedTodo: t.stable_id },
      onclick: e => { e.stopPropagation(); openTodo(t, p); } }, [
      check,
      h('button', { type: 'button', class: 'todo-text', ...(theirs ? { 'data-owner': t.owner } : {}) }, [t.text]),
      h('div', { class: 'shared-facts' }, facts),
      t.children.length ? h('div', { class: 'shared-children' }, t.children.map(c => todo(c, p))) : null,
    ]);
  }

  // ---- The window behind a card or a todo --------------------------------

  function show(title, parts) {
    const modal = document.getElementById('shared-modal');
    if (!modal.dataset.wired) {
      modal.dataset.wired = '1';
      document.getElementById('shared-close').addEventListener('click', () => modal.close());
      modal.addEventListener('click', e => { if (e.target === modal) modal.close(); });
    }
    document.getElementById('shared-title').textContent = title;
    document.getElementById('shared-body').replaceChildren(...parts.flat().filter(Boolean));
    if (!modal.open) modal.showModal();
  }

  function when(ts) {
    const at = new Date(ts);
    return isNaN(at) ? '' : at.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  function notes(list, p) {
    if (!list.length) return [];
    return [h('h3', {}, ['Notes']), ...list.map(n => {
      const name = n.author === 'agent' ? 'An agent' : (n.author === 'human' || !n.author) ? 'Someone' : n.author;
      return h('div', { class: 'shared-note' }, [person(name, p.members),
        h('div', {}, [h('b', {}, [name]), ` · ${when(n.ts)}`]),
        h('div', { class: 'shared-note-text' }, [n.text])]);
    })];
  }

  const readOnly = () => h('p', { class: 'shared-readonly' }, [`From ${data.server}. You can look at this project but not change it yet.`]);

  function openTodo(t, p) {
    const d = t.deadline ? fmtDeadline(t.deadline) : null;
    show(t.text, [
      h('div', { class: 'shared-modal-line' }, t.owner
        ? [person(t.owner, p.members), isMe(t.owner) ? 'You’re responsible' : `${t.owner} is responsible`]
        : ['Nobody has taken this yet']),
      h('div', { class: 'shared-modal-line' }, [[status(t)[1], d ? `due ${d.text}` : '', `in ${p.name}`].filter(Boolean).join(' · ')]),
      notes(t.notes, p),
      readOnly(),
    ]);
  }

  function openProject(p) {
    const row = h('select', { id: 'shared-row', 'aria-label': 'Row on your board' }, CATEGORY_ORDER.map(c =>
      h('option', { value: c, selected: c === (p.row || CATEGORY_ORDER[0]) }, [CATEGORY_LABELS[c] || c])));
    row.addEventListener('change', async () => {
      try {
        await api('PUT', `/api/shared/rows/${encodeURIComponent(p.stable_id)}`, { row: row.value });
        await reload();
      } catch (err) { toast(err.message); }
    });
    show(p.name, [
      h('h3', {}, ['Members']),
      p.members.map(m => h('div', { class: 'shared-modal-line' }, [person(m.name, p.members), isMe(m.name) ? `${m.name} (you)` : m.name])),
      h('p', { class: 'settings-hint' }, ['Only members can see this project.']),
      p.northstars.length ? [h('h3', {}, ['Northstars']), ...p.northstars.map(n => h('p', {}, [n]))] : [],
      h('h3', {}, ['Row on your board']), row,
      h('p', { class: 'settings-hint' }, ['Your choice. It doesn’t move for anyone else.']),
      notes(p.notes, p),
      readOnly(),
    ]);
  }

  // ---- Settings ----------------------------------------------------------

  const plain = err => (err.message || String(err)).replace(/^.*-> \d+: /, '');

  async function change(method, body) {
    if (busy) return;
    busy = true; problem = '';
    drawSettings(true);
    try {
      data = await api(method, '/api/shared/connection', body);
      render();
    } catch (err) { problem = plain(err); }
    busy = false;
    drawSettings(true);
  }

  function drawSettings(force) {
    const group = document.getElementById('setting-shared-projects');
    if (!group) return;
    group.hidden = !on;
    if (!on) { group.replaceChildren(); return; }
    // Don't redraw under someone pasting a code.
    if (!force && group.contains(document.activeElement)) return;
    const parts = [h('label', { for: 'shared-code' }, ['Shared projects'])];
    if (data.connected) {
      const n = data.projects.length;
      parts.push(
        h('p', { class: 'settings-hint', id: 'shared-status' }, [
          `Connected to ${data.server} as ${data.me.name}. ${n === 1 ? 'One project is' : n + ' projects are'} shared with you.`]),
        data.error ? h('p', { class: 'settings-hint remote-error', role: 'status' }, [data.error]) : null,
        h('div', {}, [h('button', { type: 'button', class: 'rows-btn small', id: 'shared-disconnect', disabled: busy,
          onclick: () => change('DELETE') }, ['Disconnect'])]));
    } else {
      const input = h('input', { type: 'text', id: 'shared-code', autocomplete: 'off', placeholder: 'Paste your code' });
      const go = () => { if (input.value.trim()) change('PUT', { code: input.value.trim() }); };
      input.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
      parts.push(
        h('p', { class: 'settings-hint' }, ['See the projects your group shares beside your own. Whoever runs the group’s Agenda gives you a code. Nothing on your board is sent.']),
        h('div', { class: 'remote-inline' }, [input, h('button', { type: 'button', class: 'rows-btn small', id: 'shared-connect',
          disabled: busy, onclick: go }, [busy ? 'Connecting…' : 'Connect'])]),
        problem ? h('p', { class: 'settings-hint remote-error', role: 'status' }, [problem]) : null);
    }
    group.replaceChildren(...parts.filter(Boolean));
  }

  window.SharedProjects = { load, addCards };
})();
