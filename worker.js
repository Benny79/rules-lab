// Runs the same Python that rolls the dice on the home server, inside the browser (Pyodide), away from the page so it stays smooth.
import {loadPyodide} from './py/pyodide.mjs';
const FILES = ['hh.py', 'sheets.py', 'sim.py', 'web.py'], BIG = {"pyodide.asm.mjs": 1250259, "pyodide.asm.wasm": 9597892, "python_stdlib.zip": 2545550};
const say = (id, o) => postMessage(Object.assign({id}, o));

async function start() {
  const all = Object.values(BIG).reduce((a, b) => a + b, 0); let got = 0;
  for (const f of Object.keys(BIG)) {           // fetched here first, so there is a real progress bar; Pyodide then takes them from the cache
    const r = await fetch('./py/' + f); if (!r.ok) throw new Error('download ' + r.status);
    const rd = r.body.getReader();
    for (;;) { const {done, value} = await rd.read(); if (done) break; got += value.length; say('start', {p: Math.min(.9, got / all * .9)}); }
  }
  const py = await loadPyodide({indexURL: new URL('./py/', import.meta.url).href});
  say('start', {p: .96});
  py.FS.mkdir('/app');
  for (const f of FILES) { const r = await fetch('./' + f); if (!r.ok) throw new Error('download ' + r.status); py.FS.writeFile('/app/' + f, await r.text()); }
  py.runPython('import sys; sys.path.insert(0, "/app"); sys.dont_write_bytecode = True; import web');
  say('start', {p: 1, done: true});
  return py.globals.get('web').call;
}
const ready = start().catch(e => { say('start', {error: String(e && e.message || e)}); throw e; });
onmessage = async e => {
  const {id, op, text} = e.data;
  try { const call = await ready; say(id, JSON.parse(call(op, text, p => say(id, {p})))); }
  catch (x) { say(id, {error: 'The dice could not start. Reload the page.'}); }
};
