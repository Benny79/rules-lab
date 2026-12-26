// Stands in for the home server: the page's requests are answered here, in this browser. The reference file never leaves the device.
window.RULES_ONLINE = true;
(() => {
  const on = {refs: {}, sheets: {}, ready: false, p: 0, err: '', jobs: {}, n: 0, w: null, note: ''};
  const TYPED = [{id: 'typed-40k', name: 'Type your own units (40k dice)', dice: '40k'}, {id: 'typed-opr', name: 'Type your own units (OnePageRules dice)', dice: 'opr'}];
  let last = ''; try { last = localStorage.getItem('rules-game') || ''; } catch (e) {}      // the game open last time, before the page picks one
  const E = v => String(v).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
  // ---- kept on this device: the files in IndexedDB, saved units in localStorage
  const db = (mode, f) => new Promise((ok, no) => {
    const o = indexedDB.open('rules-lab', 1); o.onupgradeneeded = () => o.result.createObjectStore('refs'); o.onerror = () => no(o.error);
    o.onsuccess = () => { const t = o.result.transaction('refs', mode), r = f(t.objectStore('refs')); t.oncomplete = () => { ok(r.result); o.result.close(); }; t.onerror = t.onabort = () => { no(t.error); o.result.close(); }; };
  });
  const mine = () => { try { return JSON.parse(localStorage.getItem('rules-units') || '[]'); } catch (e) { return []; } };
  const keep = u => localStorage.setItem('rules-units', JSON.stringify(u));
  // ---- the Python side
  const ask = (op, text, onp) => new Promise((ok, no) => { const id = ++on.n; on.jobs[id] = {ok, no, onp}; on.w.postMessage({id, op, text}); });
  function start() {
    on.err = ''; on.w = new Worker('./worker.js', {type: 'module'});
    on.w.onmessage = e => {
      const m = e.data;
      if (m.id === 'start') { if (m.error) on.err = 'The dice could not be downloaded (' + m.error + ').'; else { on.p = m.p; on.ready = !!m.done; } bar(); return; }
      const j = on.jobs[m.id]; if (!j) return;
      if ('p' in m) { if (j.onp) j.onp(m.p); return; }
      delete on.jobs[m.id]; 'error' in m ? j.no(new Error(m.error)) : j.ok(m.ok);
    };
    on.w.onerror = () => { on.err = 'The dice could not start in this browser. It may be too old.'; bar(); };
  }
  async function take(text) { const d = await ask('load', text); on.refs[d.ref.game.id] = d.ref; on.sheets[d.ref.game.id] = d.sheets; return d.ref; }
  async function begin() {
    let old = {}; try { const ks = await db('readonly', s => s.getAllKeys()), vs = await db('readonly', s => s.getAll()); ks.forEach((k, i) => { old[k] = vs[i]; }); } catch (e) { on.nodb = true; }
    on.known = Object.keys(old).length; start(); bar();
    for (const k of Object.keys(old)) { try { await take(old[k]); } catch (e) { on.note = 'A saved reference file could not be opened: ' + e.message; } }
    on.loaded = true; bar(); await wgLoad();
    const g = on.refs[last] ? last : last ? '' : Object.keys(on.refs)[0]; if (g && wg.gid !== g) wgGame(g);
  }
  // ---- the strip at the top: progress, then the file picker when there is nothing yet
  function bar() {
    const b = document.getElementById('on-bar'); if (!b) return;
    const none = !on.known && !Object.keys(on.refs).length;
    b.innerHTML = (on.err ? '<div class="note warn">' + E(on.err) + ' <button class="btn" onclick="location.reload()">Try again</button></div>' : !on.ready || !on.loaded ? '<div class="ftmsg" style="margin:0">' + (on.p < .9 ? 'Getting the dice ready: ' + Math.round(on.p * 100) + '%' : 'Almost ready') + '</div><div class="pbar" style="margin:6px 0 14px"><i style="width:' + Math.round(on.p * 100) + '%"></i></div>' : '') +
      (none ? '<div class="card" style="margin:0 0 14px"><b>Load your units</b><div class="ftmsg" style="margin-top:4px">On your own Rules Lab, open Reference and tap "Download the reference file". Then pick that file here. It stays in this browser and is not uploaded.</div><div class="ftbtns"><label class="btn primary" style="min-height:44px;display:inline-flex;align-items:center">Pick the file<input type="file" accept=".json,application/json" style="position:absolute;width:1px;height:1px;opacity:0" onchange="rulesFile(this)"></label></div><div class="ftmsg">No file? Choose "Type your own units" below.</div></div>' : '') +
      (on.note ? '<div class="note" role="status">' + E(on.note) + '</div>' : '');
  }
  window.rulesFile = async inp => {
    const f = inp.files[0]; inp.value = ''; if (!f) return;
    if (f.size > 4e7) { on.note = 'That file is too big to be a reference file.'; return bar(); }
    on.note = 'Opening ' + f.name + '...'; bar();
    try {
      const text = await f.text(), r = await take(text); on.known = 1; on.note = r.game.name + ' is loaded.';
      try { await db('readwrite', s => s.put(text, r.game.id)); if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {}); } catch (e) { on.note = r.game.name + ' is loaded, but this browser would not keep it. You will have to pick the file again next time.'; }
      bar(); await wgLoad(); if (wg.gid !== r.game.id) wgGame(r.game.id); if (wg.view === 'ref') rfLoad(); setTimeout(() => { on.note = ''; bar(); }, 6000);
    } catch (e) { on.note = e.message; bar(); }
  };
  window.rulesForget = async gid => {
    if (!confirm('Remove ' + on.refs[gid].game.name + ' from this device? Your own Rules Lab keeps its copy.')) return;
    await db('readwrite', s => s.delete(gid)).catch(() => {}); ask('drop', gid); delete on.refs[gid]; delete on.sheets[gid]; on.known = Object.keys(on.refs).length; wg.gid = null; bar(); wgLoad();
  };
  window.rulesRefTools = el => { const gid = wg.gid; if (!on.refs[gid]) return; const at = on.refs[gid].made; el.innerHTML = '<label class="btn" style="display:inline-flex;align-items:center">Load a newer file<input type="file" accept=".json,application/json" style="position:absolute;width:1px;height:1px;opacity:0" onchange="rulesFile(this)"></label><button class="btn danger" onclick="rulesForget(\'' + E(gid) + '\')">Remove from this device</button><div class="ftmsg" style="flex:1 0 100%;margin:0">' + (at ? 'Made on ' + new Date(at * 1000).toLocaleDateString() + '. ' : '') + 'Correct things on your own Rules Lab, then load the new file here.</div>'; };
  // ---- the answers
  function state() {
    const rs = Object.values(on.refs), games = rs.map(r => r.game).sort((a, b) => a.name.localeCompare(b.name)).concat(TYPED);
    const units = mine(), have = new Set(units.map(u => u.id)), refs = {};
    rs.forEach(r => { refs[r.game.id] = {stamp: r.stamp + ':' + r.made}; });
    return {installed: true, games, books: rs.flatMap(r => r.books.filter(b => b.id !== 'yours').map(b => ({id: b.id, name: b.name, gid: r.game.id, pages: 1, status: 'done', sheets: {state: 'done'}, tally: {}}))),
      units: units.concat(rs.flatMap(r => (r.saved || []).filter(u => !have.has(u.id)))), extracted: rs.flatMap(r => r.cards || []), sheets: rs.flatMap(r => on.sheets[r.game.id] || []), refs};
  }
  const json = (o, code) => new Response(JSON.stringify(o), {status: code || 200, headers: {'Content-Type': 'application/json'}});
  window.rulesApi = async (path, opts) => {
    if (path === '/api/state') return json(state());
    const m = path.match(/^\/api\/reference\/(\w+)$/); if (m) return on.refs[m[1]] ? json(on.refs[m[1]]) : json({error: 'not found'}, 404);
    if (path === '/api/loadout') return ask('loadout', opts.body).then(d => json(d), e => json({error: e.message}, 400));
    if (path === '/api/sim') {
      const enc = new TextEncoder();
      return new Response(new ReadableStream({start(c) { const put = o => c.enqueue(enc.encode(JSON.stringify(o) + '\n')); ask('run', opts.body, p => put({p})).then(r => put({result: r}), e => put({error: e.message})).then(() => c.close()); }}));
    }
    if (path === '/api/unit-save') { const u = Object.assign({}, JSON.parse(opts.body).unit, {id: 'own' + Date.now()}); keep(mine().filter(x => x.name !== u.name || x.gid !== u.gid).concat(u)); return json({ok: true}); }
    if (path === '/api/unit-delete') { const id = JSON.parse(opts.body).id, l = mine(); if (!l.some(u => u.id === id)) return json({error: 'This unit came with your reference file. Delete it on your own Rules Lab.'}, 400); keep(l.filter(u => u.id !== id)); return json({ok: true}); }
    return json({error: 'That only works on your own Rules Lab.'}, 400);
  };
  document.addEventListener('DOMContentLoaded', () => { document.title = 'Rules Lab simulator'; begin(); });
})();
