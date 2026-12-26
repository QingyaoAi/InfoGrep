"""Local web UI for testing InfoGrep search in a browser.

A tiny stdlib HTTP server (no extra deps) that serves a one-page search interface plus a
JSON API backed by :class:`infogrep.engine.SearchEngine`. Bound to localhost by default —
this is a local test/debug surface, not a public service.

    infogrep serve --dir <indexed-dir> --port 7421
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .config import Config
from .engine import FILE_TYPES, SearchEngine, search_across


def _reveal_in_file_manager(path: str) -> None:
    """Show ``path`` in the OS file manager: a folder is opened, and a file is selected in
    the folder that holds it. On macOS, a folder whose name has an extension may be a
    package (an app, a Keynote file) that opening would launch: it is selected instead."""
    folder = os.path.isdir(path)
    if sys.platform == "darwin":
        opens = folder and not os.path.splitext(path.rstrip("/"))[1][1:].isalpha()
        subprocess.run(["open", path] if opens else ["open", "-R", path], check=False)
    elif sys.platform.startswith("win"):
        subprocess.run(["explorer", path] if folder else ["explorer", "/select,", path],
                       check=False)
    else:  # Linux / other: open the folder (selecting a file isn't portable)
        subprocess.run(["xdg-open", path if folder else os.path.dirname(path)], check=False)

# Uncommon, easy-to-type default port (in the dynamic range, unlikely to collide).
DEFAULT_PORT = 7421

# The largest request body read: a web form's fields, as the browser extension posts them.
_MAX_BODY = 2_000_000

# InfoGrep's logo (the app icon: stacked document cards with a glowing / / regex scan bar
# on a titanium rounded square) at 48 px, inlined so the single-file server needs no static
# asset route. It is the shape of macos/assets/AppIcon.icns without its margin and shadow;
# docs/assets has larger copies.
_LOGO_PNG_B64 = (
    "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"
)


def _icon_data_uri() -> str:
    return "data:image/png;base64," + _LOGO_PNG_B64


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<link rel="icon" type="image/png" href="__ICON_DATA_URI__"/>
<title>InfoGrep</title>
<style>
  :root {
    --bg:#0e1116; --panel:#151a22; --card:#1a212c; --fg:#e8eaef; --mut:#8b93a7;
    --acc:#4f9cf9; --acc-fg:#08192e; --bd:#242c3a; --bd-soft:#1e2632;
    --ok:#3ecf8e; --warn:#f5a623; --danger:#ef6a6a; --mark:#3b5f96;
    --shadow:0 1px 2px rgba(0,0,0,.4), 0 8px 24px rgba(0,0,0,.25);
  }
  @media (prefers-color-scheme: light) {
    :root {
      --bg:#f5f6f8; --panel:#ffffff; --card:#ffffff; --fg:#1c2430; --mut:#69748c;
      --acc:#2f7de1; --acc-fg:#ffffff; --bd:#dde3ec; --bd-soft:#e8edf4;
      --ok:#1d9e6f; --warn:#c07d0a; --danger:#cc4444; --mark:#cfe3ff;
      --shadow:0 1px 2px rgba(20,30,50,.06), 0 8px 24px rgba(20,30,50,.06);
    }
  }
  * { box-sizing:border-box; }
  html, body { margin:0; }
  body { background:var(--bg); color:var(--fg);
    font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",sans-serif; }
  header { position:sticky; top:0; z-index:5; backdrop-filter:blur(10px);
    background:color-mix(in srgb, var(--bg) 82%, transparent);
    border-bottom:1px solid var(--bd-soft); }
  .bar { max-width:880px; margin:0 auto; padding:12px 20px; display:flex; align-items:center; gap:12px; }
  .brand { font-size:17px; font-weight:700; letter-spacing:.2px; display:flex; align-items:center; gap:8px; }
  .brand .logo { width:20px; height:20px; display:block; }
  .brand .ver { font-size:11px; font-weight:500; color:var(--mut); border:1px solid var(--bd);
    border-radius:20px; padding:1px 8px; }
  .bar .spacer { flex:1; }
  main { max-width:880px; margin:0 auto; padding:20px; }

  /* folder card */
  .folder { background:var(--panel); border:1px solid var(--bd); border-radius:14px;
    padding:14px 16px; box-shadow:var(--shadow); margin-bottom:18px; }
  .folder .row1 { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  select, input[type=number], input[type=time] { padding:8px 10px; background:var(--card);
    color:var(--fg); border:1px solid var(--bd); border-radius:9px; font-size:14px; }
  select#dir { font-weight:600; max-width:320px; }
  .fpath { color:var(--mut); font-size:12px; margin-top:6px; word-break:break-all; }
  .fstats { display:flex; gap:14px; flex-wrap:wrap; align-items:center; margin-top:10px;
    color:var(--mut); font-size:13px; }
  .fstats b { color:var(--fg); font-weight:600; }
  .pill { font-size:11.5px; padding:2px 9px; border-radius:20px; border:1px solid var(--bd); }
  .pill.ok { color:var(--ok); border-color:color-mix(in srgb, var(--ok) 40%, var(--bd)); }
  .pill.warn { color:var(--warn); border-color:color-mix(in srgb, var(--warn) 40%, var(--bd)); }
  .pill.busy { color:var(--acc); border-color:color-mix(in srgb, var(--acc) 40%, var(--bd)); }
  .factions { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:12px;
    padding-top:12px; border-top:1px solid var(--bd-soft); }
  button { font:inherit; cursor:pointer; border-radius:9px; border:1px solid var(--bd);
    background:var(--card); color:var(--fg); padding:7px 13px; font-size:13.5px; }
  button:hover { border-color:var(--acc); }
  button.primary { background:var(--acc); border-color:var(--acc); color:var(--acc-fg); font-weight:600; }
  button.danger:hover { border-color:var(--danger); color:var(--danger); }
  button:disabled { opacity:.5; cursor:default; }
  .sched { display:flex; align-items:center; gap:8px; margin-left:auto; color:var(--mut); font-size:13.5px; }
  .switch { position:relative; width:36px; height:21px; }
  .switch input { opacity:0; width:0; height:0; }
  .knob { position:absolute; inset:0; background:var(--bd); border-radius:20px; transition:.15s; }
  .knob:before { content:""; position:absolute; width:15px; height:15px; border-radius:50%;
    background:#fff; top:3px; left:3px; transition:.15s; }
  .switch input:checked + .knob { background:var(--acc); }
  .switch input:checked + .knob:before { transform:translateX(15px); }

  /* search */
  .searchbar { display:flex; gap:10px; }
  .searchbar input[type=text] { flex:1; padding:13px 16px; font-size:16px; background:var(--panel);
    color:var(--fg); border:1px solid var(--bd); border-radius:12px; outline:none; }
  .searchbar input[type=text]:focus { border-color:var(--acc);
    box-shadow:0 0 0 3px color-mix(in srgb, var(--acc) 22%, transparent); }
  .searchbar button { padding:0 22px; border-radius:12px; font-size:15px; }
  .controls { display:flex; gap:14px; align-items:center; flex-wrap:wrap; margin:12px 0 4px; }
  .seg { display:flex; background:var(--panel); border:1px solid var(--bd); border-radius:10px;
    padding:3px; gap:2px; }
  .seg label { padding:5px 12px; border-radius:8px; font-size:13px; color:var(--mut); cursor:pointer; }
  .seg input { display:none; }
  .seg input:checked + span { }
  .seg label:has(input:checked) { background:var(--acc); color:var(--acc-fg); font-weight:600; }
  .chk { color:var(--mut); display:flex; align-items:center; gap:6px; font-size:13.5px; }
  #types { width:fit-content; flex-wrap:wrap; margin:8px 0 4px; }
  .knum { display:flex; align-items:center; gap:6px; color:var(--mut); font-size:13.5px; }
  .knum input { width:60px; }

  /* results */
  .meta { color:var(--mut); font-size:13px; margin:14px 2px 8px; min-height:18px; }
  .meta .err { color:var(--danger); }
  .hit { background:var(--card); border:1px solid var(--bd); border-radius:12px;
    padding:12px 15px; margin:10px 0; transition:border-color .12s, transform .12s; }
  /* file-type tag: the extension, tinted by kind (the launcher uses the same colours) */
  .tag { font-size:10.5px; font-weight:650; letter-spacing:.3px; text-transform:uppercase;
    padding:2px 8px; border-radius:20px; color:var(--tc, var(--mut));
    background:color-mix(in srgb, var(--tc, var(--mut)) 18%, transparent); }
  .tag.t-pdf { --tc:#ff453a; } .tag.t-doc { --tc:#0a84ff; } .tag.t-slides { --tc:#ff9f0a; }
  .tag.t-sheet { --tc:#30d158; } .tag.t-image { --tc:#bf5af2; } .tag.t-data { --tc:#40c8e0; }
  .tag.t-folder { --tc:#ffd60a; }
  @media (prefers-color-scheme: light) {
    .tag.t-pdf { --tc:#d70015; } .tag.t-doc { --tc:#0040dd; } .tag.t-slides { --tc:#c93400; }
    .tag.t-sheet { --tc:#248a3d; } .tag.t-image { --tc:#8944ab; } .tag.t-data { --tc:#0071a4; }
    .tag.t-folder { --tc:#a05a00; }
  }
  .hit.openable { cursor:pointer; }
  .hit.openable:hover { border-color:var(--acc); }
  .hit .top { display:flex; gap:9px; align-items:baseline; flex-wrap:wrap; }
  .hit .fname { font-weight:650; font-size:14.5px; }
  .hit .score { color:var(--mut); font-size:12px; font-variant-numeric:tabular-nums; }
  .badge { font-size:10.5px; padding:2px 8px; border-radius:20px; border:1px solid var(--bd);
    color:var(--acc); background:color-mix(in srgb, var(--acc) 10%, transparent); }
  .hit .reveal { margin-left:auto; font-size:11px; color:var(--mut); white-space:nowrap; }
  .hit .path { color:var(--mut); font-size:11.5px; margin-top:2px; word-break:break-all; }
  .snip { margin-top:7px; color:color-mix(in srgb, var(--fg) 82%, var(--mut)); white-space:pre-wrap;
    font-size:13.5px; overflow-wrap:anywhere; }
  mark { background:var(--mark); color:inherit; border-radius:3px; padding:0 1px; }
  .empty { text-align:center; color:var(--mut); padding:40px 0 20px; }
  /* an answer (Ask mode): what the agent did, what it concluded, the files it used */
  .answer { background:var(--card); border:1px solid var(--bd); border-radius:12px;
    padding:14px 16px; margin:10px 0; }
  .answer .steps { color:var(--mut); font-size:12.5px; }
  .answer .steps div:before { content:"› "; }
  .answer .text { white-space:pre-wrap; overflow-wrap:anywhere; font-size:14.5px; margin-top:10px; }
  .answer .srcs { margin-top:12px; padding-top:10px; border-top:1px solid var(--bd-soft);
    color:var(--mut); font-size:12.5px; }
  .answer .src { color:var(--acc); cursor:pointer; word-break:break-all; margin-top:3px; }
  .spin { display:inline-block; width:14px; height:14px; border:2px solid var(--mut);
    border-top-color:transparent; border-radius:50%; animation:sp .7s linear infinite;
    vertical-align:-2px; margin-right:6px; }
  @keyframes sp { to { transform:rotate(360deg); } }
  footer { max-width:880px; margin:0 auto; padding:10px 20px 26px; color:var(--mut); font-size:12px; }
  footer a { color:var(--mut); }
</style>
</head>
<body>
<header><div class="bar">
  <div class="brand"><img class="logo" src="__ICON_DATA_URI__" alt=""/> InfoGrep <span class="ver" id="ver"></span></div>
  <div class="spacer"></div>
  <button id="adddir" title="Choose a new folder to index">＋ Index a folder</button>
</div></header>

<main>
  <section class="folder">
    <div class="row1">
      <select id="dir" title="Folder to search"></select>
      <span id="fstate"></span>
    </div>
    <div class="fpath" id="fpath"></div>
    <div class="fstats" id="fstats"></div>
    <div class="factions">
      <button id="reindex" title="Incremental update: only changed files are re-read">↻ Update index</button>
      <button id="rebuild" title="Re-extract and re-index everything from scratch">Full rebuild</button>
      <button id="forget" class="danger" title="Delete this folder's index (the folder itself is untouched)">Remove index</button>
      <div class="sched" title="Re-index this folder automatically every day (macOS)">
        <label class="switch"><input type="checkbox" id="sched"/><span class="knob"></span></label>
        <span>daily at</span>
        <input type="time" id="schedat" value="03:00"/>
      </div>
    </div>
  </section>

  <form class="searchbar" id="f">
    <input type="text" id="q" placeholder="Search file contents…  ( / to focus )" autofocus autocomplete="off"/>
    <button id="go" class="primary" type="submit">Search</button>
  </form>

  <div class="controls">
    <div class="seg" id="modes" title="Retrieval mode">
      <label title="All retrievers fused with reciprocal rank fusion"><input type="radio" name="mode" value="hybrid" checked/><span>Hybrid</span></label>
      <label title="BM25 keyword search (exact terms, names, symbols)"><input type="radio" name="mode" value="sparse"/><span>Keyword</span></label>
      <label title="Embedding search (meaning and paraphrase)"><input type="radio" name="mode" value="dense"/><span>Semantic</span></label>
      <label title="Obsidian knowledge-base graph"><input type="radio" name="mode" value="kb"/><span>Notes</span></label>
      <label title="Folder/filename metadata graph"><input type="radio" name="mode" value="graph"/><span>Folders</span></label>
      <label id="askmode" style="display:none" title="A DeepSeek Harness agent searches and reads your files to answer a question"><input type="radio" name="mode" value="ask"/><span>Ask</span></label>
    </div>
    <div class="knum" id="kwrap"><span>results</span><input type="number" id="k" value="10" min="1" max="50"/></div>
    <label class="chk" id="prfwrap" title="RM3 pseudo-relevance feedback: expand the query with terms from top results">
      <input type="checkbox" id="prf"/> query expansion</label>
    <label class="chk" id="noteswrap" title="Let the agent search the Obsidian knowledge base too">
      <input type="checkbox" id="notes" checked/> include notes</label>
    <label class="chk" id="followwrap" title="Continue the conversation the last answer belongs to">
      <input type="checkbox" id="follow"/> follow-up on the last answer</label>
  </div>

  <div class="seg" id="types" title="Only show results of one file type"></div>
  <div class="meta" id="meta"></div>
  <div id="results"></div>
</main>
<footer><span id="local">Local-first search — nothing leaves this machine.</span> <a href="https://github.com/QingyaoAi/InfoGrep">GitHub</a></footer>

<script>
const $ = id => document.getElementById(id);
let INDEXES = [];          // /api/indexes payload entries
let TYPES = [];            // file-type groups: {id, label, exts}
let POLL = null;           // status poll timer while indexing
function curDir(){ return $('dir').value || ''; }
function entry(dir){ return INDEXES.find(i => i.dir === dir); }
function mode(){ return document.querySelector('#modes input:checked').value; }
function ftype(){ const e = document.querySelector('#types input:checked'); return e ? e.value : ''; }
function typeOf(ext){ const t = TYPES.find(t => t.exts.includes(ext)); return t ? t.id : ''; }
function renderTypes(types){
  if (TYPES.length === types.length) return;   // already drawn (keep the current choice)
  TYPES = types;
  $('types').innerHTML = [{id:'', label:'All types'}].concat(types).map((t, i) =>
    '<label><input type="radio" name="ftype" value="' + esc(t.id) + '"' + (i ? '' : ' checked') +
    '/><span>' + esc(t.label) + '</span></label>').join('');
}

function esc(s){ const d = document.createElement('div'); d.textContent = s == null ? '' : s; return d.innerHTML; }
function highlight(text, q){
  let h = esc(text);
  const terms = (q || '').split(/\s+/).filter(t => t.length > 1)
    .map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (terms.length) h = h.replace(new RegExp('(' + terms.join('|') + ')', 'gi'), '<mark>$1</mark>');
  return h;
}
function ago(ts){
  const s = Date.now()/1000 - ts;
  if (s < 90) return 'just now';
  if (s < 5400) return Math.round(s/60) + ' min ago';
  if (s < 129600) return Math.round(s/3600) + ' h ago';
  return Math.round(s/86400) + ' d ago';
}
function el(tag, cls, html){ const e = document.createElement(tag); if (cls) e.className = cls;
  if (html != null) e.innerHTML = html; return e; }
function note(html, isErr){ $('meta').innerHTML = isErr ? '<span class="err">'+html+'</span>' : html; }

// ---- folder card -----------------------------------------------------------
async function loadIndexes(keep){
  try{
    const d = await (await fetch('/api/indexes')).json();
    $('ver').textContent = d.version ? 'v' + d.version : '';
    $('askmode').style.display = d.ask ? '' : 'none';   // answering questions needs dsh
    INDEXES = d.indexes || [];
    renderTypes(d.types || []);
    const sel = $('dir'); const prev = keep || sel.value || d.default;
    sel.innerHTML = '';
    for (const i of INDEXES){
      const o = document.createElement('option'); o.value = i.dir;
      o.textContent = i.name + (i.indexing ? '  (indexing…)' : '');
      sel.appendChild(o);
    }
    if ([...sel.options].some(o => o.value === prev)) sel.value = prev;
    renderFolder();
    syncMode();
  }catch(e){}
}
async function renderFolder(){
  const dir = curDir(); const i = entry(dir);
  $('fpath').textContent = dir;
  $('sched').checked = !!(i && i.scheduled);
  if (i && i.schedule_at) $('schedat').value = i.schedule_at;
  for (const b of ['reindex','rebuild','forget']) $(b).disabled = !dir || !!(i && i.indexing);
  if (!dir){ $('fstate').innerHTML = ''; $('fstats').innerHTML = ''; return; }
  if (i && i.indexing){
    $('fstate').innerHTML = '<span class="pill busy"><span class="spin"></span>indexing…</span>';
    startPoll(dir);
  }
  try{
    const s = await (await fetch('/api/status?dir=' + encodeURIComponent(dir))).json();
    if (!s.indexed){
      $('fstate').innerHTML = '<span class="pill warn">not indexed</span>';
      $('fstats').innerHTML = 'Click <b>↻ Update index</b> to build the index for this folder.';
      return;
    }
    const bits = ['<span><b>' + Number(s.n_files).toLocaleString() + '</b> files</span>',
                  '<span><b>' + Number(s.n_passages).toLocaleString() + '</b> passages</span>'];
    if (s.last_indexed_at) bits.push('<span>indexed <b>' + ago(Number(s.last_indexed_at)) + '</b></span>');
    $('fstats').innerHTML = bits.join(' · ');
    if (!(i && i.indexing)){
      $('fstate').innerHTML = '<span class="pill">indexed</span>';
      checkStaleness(dir);  // slow folder walk; fills in stale/up-to-date when done
    }
  }catch(e){ $('fstate').innerHTML = ''; $('fstats').textContent = 'status unavailable'; }
}
let STALE_PENDING = null;  // folder whose staleness walk is in flight (dedupe)
async function checkStaleness(dir){
  if (STALE_PENDING === dir) return;
  STALE_PENDING = dir;
  try{
    const s = await (await fetch('/api/status?dir=' + encodeURIComponent(dir) + '&stale=1')).json();
    if (dir !== curDir() || !s.indexed) return;
    const i = entry(dir);
    if (i && i.indexing) return;
    $('fstate').innerHTML = s.stale
      ? '<span class="pill warn">stale · ' + s.pending + ' pending</span>'
      : '<span class="pill ok">up to date</span>';
    if (s.stale) $('fstats').innerHTML +=
      ' · <span>+' + s.pending_added + ' ~' + s.pending_modified + ' −' + s.pending_deleted + '</span>';
  }catch(e){}
  finally{ if (STALE_PENDING === dir) STALE_PENDING = null; }
}
function startPoll(dir){
  if (POLL) return;
  POLL = setInterval(async () => {
    await loadIndexes(dir);
    const i = entry(dir);
    if (!i || !i.indexing){ clearInterval(POLL); POLL = null; renderFolder(); }
  }, 2000);
}

// ---- actions ---------------------------------------------------------------
async function runIndex(dir, full){
  note('<span class="spin"></span>' + (full ? 'rebuilding' : 'updating') + ' index for ' + esc(dir) + ' …');
  try{
    const p = new URLSearchParams({dir, full: full ? '1' : '0'});
    const r = await (await fetch('/api/index?' + p, {method:'POST'})).json();
    if (r.ok === false){ note('Index: ' + esc(r.error || 'failed'), true); return; }
    await loadIndexes(dir); startPoll(dir);
  }catch(e){ note('Index: ' + esc(String(e)), true); }
}
async function addFolder(){
  const dir = prompt('Absolute path of a folder to index:');
  if (dir) runIndex(dir.trim(), false);
}
async function forgetIndex(){
  const dir = curDir(); if (!dir) return;
  if (!confirm('Remove the index for\n' + dir + ' ?\n\n(The folder itself is not touched.)')) return;
  try{
    const r = await (await fetch('/api/forget?dir=' + encodeURIComponent(dir), {method:'POST'})).json();
    if (!r.ok){ note('Remove: ' + esc(r.error || 'failed'), true); return; }
    note('Index removed for ' + esc(dir));
    await loadIndexes();
  }catch(e){ note('Remove: ' + esc(String(e)), true); }
}
async function applySchedule(){
  const dir = curDir(); if (!dir){ $('sched').checked = false; return; }
  const on = $('sched').checked, at = $('schedat').value || '03:00';
  try{
    const p = new URLSearchParams({dir, on: on ? '1' : '0', at});
    const r = await (await fetch('/api/schedule?' + p, {method:'POST'})).json();
    if (!r.ok){ note('Daily reindex: ' + esc(r.error || 'failed'), true); $('sched').checked = !on; return; }
    note(r.scheduled ? 'Daily reindex ON at ' + at + ' — ' + esc(dir) : 'Daily reindex off — ' + esc(dir));
    await loadIndexes(dir);
  }catch(e){ note('Daily reindex: ' + esc(String(e)), true); $('sched').checked = !on; }
}

// ---- search ----------------------------------------------------------------
async function search(ev){
  if (ev) ev.preventDefault();
  const q = $('q').value.trim(); if (!q) return;
  if (mode() === 'ask') return ask(q);
  $('go').disabled = true; note('<span class="spin"></span>searching…'); $('results').innerHTML = '';
  try{
    const p = new URLSearchParams({q, mode: mode(), k: $('k').value,
      prf: $('prf').checked ? '1' : '0', dir: curDir()});
    if (ftype()) p.set('type', ftype());
    const r = await (await fetch('/api/search?' + p)).json();
    if (r.error){ note(esc(r.error), true); return; }
    const used = (r.used || []).join(', ') || '—';
    let m = r.results.length + ' result(s) · retrievers: ' + esc(used);
    const sk = Object.entries(r.skipped || {});
    if (sk.length) m += ' · skipped: ' + esc(sk.map(([k,v]) => k + ' (' + v + ')').join(', '));
    note(m);
    for (const h of r.results){
      const folder = h.kind === 'folder';
      const card = el('div', 'hit');
      const top = el('div', 'top');
      top.appendChild(el('span', 'fname', esc(h.filename || h.path) + (h.page != null ? '  · p.' + h.page : '')));
      if (folder) top.appendChild(el('span', 'tag t-folder', 'folder'));
      else if (h.ext) top.appendChild(el('span', 'tag t-' + typeOf(h.ext), esc(h.ext)));
      top.appendChild(el('span', 'score', '[' + Number(h.score).toFixed(3) + ']'));
      top.appendChild(el('span', 'badge', esc(h.retriever)));
      if (h.abs_path){
        top.appendChild(el('span', 'reveal', folder ? '📂 open' : '📂 open folder'));
        card.classList.add('openable');
        card.title = folder ? 'Open this folder' : 'Open this file’s folder';
        card.addEventListener('click', () => { if (!String(window.getSelection())) reveal(h.abs_path); });
      }
      card.appendChild(top);
      card.appendChild(el('div', 'path', esc(h.abs_path || h.path)));
      card.appendChild(el('div', 'snip', highlight((h.snippet || '').trim(), q)));
      $('results').appendChild(card);
    }
    if (!r.results.length) $('results').appendChild(el('div', 'empty', 'No matches.'));
  }catch(e){ note(esc(String(e)), true); }
  finally{ $('go').disabled = false; }
}
async function reveal(path){
  try{
    const res = await (await fetch('/api/open?path=' + encodeURIComponent(path))).json();
    if (!res.ok) note('Could not open: ' + esc(res.error || 'error'), true);
  }catch(e){ note('Could not open: ' + esc(String(e)), true); }
}

// ---- ask -------------------------------------------------------------------
let ASKED = 0;      // the question on screen; polls for an earlier one are dropped
let SESSION = '';   // the conversation the last answer belongs to, for a follow-up
async function ask(q){
  $('go').disabled = true; note('<span class="spin"></span>thinking…'); $('results').innerHTML = '';
  try{
    const p = new URLSearchParams({q, dir: curDir()});
    if ($('follow').checked && SESSION) p.set('session', SESSION);
    if ($('notes').checked && (entry(curDir()) || {}).kb) p.set('notes', '1');
    const r = await (await fetch('/api/ask?' + p, {method:'POST'})).json();
    if (!r.ok){ note(esc(r.error || 'failed'), true); $('go').disabled = false; return; }
    ASKED = r.id; pollAsk(r.id);
  }catch(e){ note(esc(String(e)), true); $('go').disabled = false; }
}
async function pollAsk(id){
  if (id !== ASKED) return;
  let s;
  try{ s = await (await fetch('/api/ask?id=' + id)).json(); }
  catch(e){ note(esc(String(e)), true); $('go').disabled = false; return; }
  if (id !== ASKED) return;
  const steps = s.steps || [], sources = s.sources || [];
  $('results').innerHTML = '';
  if (steps.length || s.answer){
    const card = el('div', 'answer');
    if (steps.length) card.appendChild(el('div', 'steps', steps.map(t => '<div>' + esc(t) + '</div>').join('')));
    if (s.answer) card.appendChild(el('div', 'text', esc(s.answer)));
    if (sources.length){
      const box = el('div', 'srcs', 'Sources');
      for (const path of sources){
        const row = el('div', 'src', '📂 ' + esc(path));
        row.title = 'Open this file’s folder';
        row.addEventListener('click', () => reveal(path));
        box.appendChild(row);
      }
      card.appendChild(box);
    }
    $('results').appendChild(card);
  }
  if (s.status === 'running'){ setTimeout(() => pollAsk(id), 700); return; }
  $('go').disabled = false;
  if (s.status === 'done'){ SESSION = s.session || ''; note('answered from ' + sources.length + ' file(s)'); syncMode(); }
  else note(esc(s.error || s.status), true);
}
// Show the controls that mean something in the current mode.
function syncMode(){
  const m = mode(), asking = m === 'ask';
  $('prfwrap').style.display = (m === 'hybrid' || m === 'sparse') ? '' : 'none';
  $('kwrap').style.display = asking ? 'none' : '';
  $('types').style.display = asking ? 'none' : '';
  $('followwrap').style.display = (asking && SESSION) ? '' : 'none';
  $('noteswrap').style.display = (asking && (entry(curDir()) || {}).kb) ? '' : 'none';
  $('q').placeholder = asking ? 'Ask a question about your files…' : 'Search file contents…  ( / to focus )';
  $('go').textContent = asking ? 'Ask' : 'Search';
  $('local').textContent = asking
    ? 'An answer is written by the model dsh uses: the passages the agent reads are sent to it.'
    : 'Local-first search — nothing leaves this machine.';
}
// Have the server open this folder's index now, so the first search isn't the slow one.
function warm(){ const d = curDir(); if (d) fetch('/api/warm?dir=' + encodeURIComponent(d)).catch(() => {}); }

// ---- wiring ----------------------------------------------------------------
$('f').addEventListener('submit', search);
$('adddir').addEventListener('click', addFolder);
$('reindex').addEventListener('click', () => runIndex(curDir(), false));
$('rebuild').addEventListener('click', () => {
  if (confirm('Fully rebuild the index for\n' + curDir() + ' ?\n\nEvery file is re-extracted (can take a while).'))
    runIndex(curDir(), true);
});
$('forget').addEventListener('click', forgetIndex);
$('sched').addEventListener('change', applySchedule);
$('schedat').addEventListener('change', () => { if ($('sched').checked) applySchedule(); });
$('dir').addEventListener('change', () => { renderFolder(); syncMode(); warm(); $('q').focus(); });
$('modes').addEventListener('change', syncMode);
$('types').addEventListener('change', () => search());   // re-run the query for that type
document.addEventListener('keydown', e => {
  if (e.key === '/' && document.activeElement !== $('q')){ e.preventDefault(); $('q').focus(); }
});
syncMode();
loadIndexes().then(warm);
</script>
</body>
</html>"""

PAGE = PAGE.replace("__ICON_DATA_URI__", _icon_data_uri())


def _make_handler(directory: Path):
    import threading

    from .config import index_home, indexed_dirs

    default_dir = str(Config.load(directory).target_dir)
    engines: dict[str, SearchEngine] = {}  # dir -> SearchEngine (warm searchers)
    jobs: dict[str, str] = {}  # dir -> "running" | "done" | "error: ..."
    # The one question being answered, or the last one that was, and the same for the one
    # web form being filled in (see start_job).
    asked: dict = {"job": None, "run": None}
    filling: dict = {"job": None, "run": None}
    state_lock = threading.Lock()

    def engine_for(d: str | None) -> SearchEngine:
        key = str(Path(d).expanduser().resolve()) if d else default_dir
        with state_lock:
            eng = engines.get(key)
            if eng is None:
                eng = engines[key] = SearchEngine(Config.load(key))
            return eng

    def all_engines() -> list[SearchEngine]:
        """An engine per folder that has an index (``scope=all`` searches them together)."""
        return [engine_for(str(d)) for d in indexed_dirs()]

    def has_vault(cfg: Config) -> bool:
        from .retrieval.kb import vault_root

        root = vault_root(cfg.kb)
        return root is not None and root.is_dir()

    def list_indexes() -> list[dict]:
        from . import scheduler
        from .indexer import Indexer

        schedules = {
            a["directory"]: f"{a['hour']:02d}:{a['minute']:02d}" for a in scheduler.list_agents()
        }
        out: list[dict] = []
        root = index_home() / "indexes"
        if root.is_dir():
            for d in sorted(root.iterdir()):
                src = d / "source.txt"
                if not src.is_file():
                    continue
                target = src.read_text().strip()
                cfg = Config.load(target)
                info = {
                    "dir": target,
                    "name": Path(target).name,
                    "scheduled": scheduler.is_scheduled(Path(target)),
                    "schedule_at": schedules.get(target),
                    # Lets clients offer (or hide) a notes toggle: there is a vault to search.
                    "kb": cfg.kb.enabled and has_vault(cfg),
                }
                try:  # fast: read the manifest, don't walk the filesystem
                    st = Indexer(cfg).status(check_staleness=False)
                    info.update(indexed=st.get("indexed", False),
                                n_files=st.get("n_files"), n_passages=st.get("n_passages"))
                except Exception:
                    info["indexed"] = False
                with state_lock:
                    info["indexing"] = jobs.get(str(Path(target).resolve())) == "running"
                out.append(info)
        return out

    def effective_default(indexes: list[dict]) -> str:
        """The folder clients should search by default: the server's configured
        default if it has an index, otherwise the first indexed folder (searching
        an unindexed default silently returns nothing)."""
        if any(i["dir"] == default_dir and i.get("indexed") for i in indexes):
            return default_dir
        return next((i["dir"] for i in indexes if i.get("indexed")), default_dir)

    def start_index(d: str, full: bool = False) -> dict:
        target = Path(d).expanduser()
        if not target.is_dir():
            return {"ok": False, "error": "not a directory"}
        key = str(target.resolve())
        with state_lock:
            if jobs.get(key) == "running":
                return {"ok": True, "status": "already running", "dir": key}
            jobs[key] = "running"

        def run():
            from .indexer import Indexer

            try:
                Indexer(Config.load(key)).reindex(full=full)
                result = "done"
            except Exception as exc:
                result = f"error: {exc}"
            with state_lock:
                jobs[key] = result
                engines.pop(key, None)  # drop cached engine so search reopens fresh index

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True, "status": "started", "dir": key}

    def set_schedule(d: str, on: bool, at: str) -> dict:
        """Enable/disable the daily incremental reindex agent for a folder (macOS)."""
        from . import scheduler

        if not d:
            return {"ok": False, "error": "no directory"}
        target = Path(d).expanduser().resolve()
        try:
            if on:
                hour, minute = (int(x) for x in at.split(":", 1))
                scheduler.install(target, hour=hour, minute=minute)
            else:
                scheduler.uninstall(target)
        except ValueError:
            return {"ok": False, "error": f"invalid time: {at!r} (use HH:MM)"}
        except RuntimeError as exc:  # e.g. not macOS
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, "scheduled": scheduler.is_scheduled(target), "dir": str(target)}

    def forget_index(d: str) -> dict:
        """Delete a folder's side-car index (and its schedule). Never touches the folder."""
        import shutil

        from . import scheduler
        from .config import index_dir_for

        if not d:
            return {"ok": False, "error": "no directory"}
        target = Path(d).expanduser().resolve()
        idx = index_dir_for(target)
        # Only ever delete inside $INFOGREP_HOME/indexes (the side-car location).
        root = (index_home() / "indexes").resolve()
        if root not in idx.resolve().parents:
            return {"ok": False, "error": "not an InfoGrep index location"}
        key = str(target)
        with state_lock:
            if jobs.get(key) == "running":
                return {"ok": False, "error": "indexing is running; try again when it finishes"}
            jobs.pop(key, None)
            engines.pop(key, None)
        try:
            scheduler.uninstall(target)
        except Exception:
            pass  # best-effort; the index removal below is what matters
        if idx.is_dir():
            shutil.rmtree(idx)
        return {"ok": True, "dir": key}

    def start_job(slot: dict, make, report: dict, done, on_event=None) -> dict:
        """Set a dsh agent to work in ``slot`` and follow it; poll it with job_state.

        One job runs in a slot at a time: starting another stops the one in flight.
        ``make`` starts the agent, ``report`` is what the job tells its client besides the
        agent's steps, and ``done`` turns the agent's answer into the rest of that.
        ``on_event`` optionally handles extra streaming events while the job runs.
        """
        from .ask import AskError

        with state_lock:
            running, previous = slot["run"], slot["job"]
        if running is not None:
            running.cancel()
        try:
            run = make()
        except AskError as exc:
            return {"ok": False, "error": str(exc)}
        job = {"id": (previous["id"] if previous else 0) + 1, "status": "running",
               "steps": [], "error": "", **report}
        with state_lock:
            slot.update(job=job, run=run)

        def work():
            try:
                for event in run.events():
                    kind = event["type"]
                    # Outside the lock: making sense of an answer may mean reading files.
                    result = done(event) if kind == "answer" else {}
                    extra = (on_event(event)
                             if on_event is not None and kind not in ("session", "step", "answer")
                             else None)
                    with state_lock:
                        if kind == "session":
                            job["session"] = event["id"]
                        elif kind == "step":
                            job["steps"].append(event["text"])
                        elif kind == "answer":
                            job.update(status="done", **result)
                        elif extra:
                            for key, items in extra.items():
                                job[key].extend(items)
            except AskError as exc:
                with state_lock:
                    job.update(status="cancelled" if run.cancelled else "error", error=str(exc))
            except Exception as exc:  # report it to the client rather than hang its poll
                with state_lock:
                    job.update(status="error", error=f"{type(exc).__name__}: {exc}")
            finally:
                with state_lock:
                    if slot["run"] is run:
                        slot["run"] = None

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True, "id": job["id"]}

    def job_state(slot: dict, job_id: str) -> dict:
        """Where a job stands: the agent's steps so far, and its result once there is one."""
        with state_lock:
            job = slot["job"]
            if job is None or (job_id and job_id != str(job["id"])):
                return {"status": "gone"}
            out = {**job, "steps": list(job["steps"])}
            if "values" in job:
                out["values"] = list(job["values"])
            return out

    def cancel_job(slot: dict) -> dict:
        with state_lock:
            running = slot["run"]
        if running is not None:
            running.cancel()
        return {"ok": True}

    def start_ask(
        question: str, d: str | None, everywhere: bool, session: str, server: str, notes: bool
    ) -> dict:
        """Hand a question to a dsh agent (see :mod:`infogrep.ask`)."""
        from .ask import Ask

        target = None if everywhere else engine_for(d).config.target_dir
        return start_job(
            asked,
            lambda: Ask(question, directory=target, session=session or None, server=server,
                        notes=notes),
            {"question": question, "answer": "", "sources": [], "session": session},
            lambda event: {"answer": event["text"], "sources": event["sources"]},
        )

    def newer_mention(name: str, since: float, source: str) -> bool:
        """Whether a file changed after ``since`` (other than ``source``) mentions ``name``:
        then a remembered fact about it may be out of date."""
        engines = all_engines()
        try:
            out = search_across(engines, "sparse", name, k=10) if engines else None
        except Exception:
            return False  # no keyword index to ask: the fact goes unchecked this time
        return any(r.kind == "file" and r.mtime and r.mtime > since and r.abs_path != source
                   for r in (out.results if out else []))

    def start_fill(form: dict, d: str | None, everywhere: bool, session: str, server: str) -> dict:
        """Have a dsh agent work out what goes in a web form (see :mod:`infogrep.fill`).

        ``form`` is what the browser extension read off the page: ``page``, ``fields``, the
        user's ``note``, ``changed`` for a later round of the same form, ``memory``: false
        to leave what is remembered about the user (:mod:`infogrep.memory`) out of it, and
        ``reuse``: false to look up afresh what the page was given last time. The job ends
        with a value for each field that could be filled (``again`` on one the page had
        last time), and ``learned``, how many remembered facts the agent's findings added
        or changed. A page whose fields were all seen last time doesn't need the agent.
        """
        from . import ask as ask_mod
        from . import fill
        from .memory import FormMemory, PageAnswers

        fields = fill.clean_fields(form.get("fields"))
        if not fields:
            return {"ok": False, "error": "no fields to fill in"}
        target = None if everywhere else engine_for(d).config.target_dir
        remember = form.get("memory") is not False
        instruction = fill._clip(form.get("instruction"), fill._NOTE)
        targeted = form.get("targeted") is True
        page = form.get("page") if isinstance(form.get("page"), dict) else {}
        known, ask = [], fields
        if remember and form.get("reuse") is not False and not targeted and not instruction:
            known, ask = PageAnswers.load().recall(fill._clip(page.get("url"), 1000), fields,
                                                   FormMemory.load())

        waiting = {f["id"]: f for f in ask}
        streamed: list[dict] = []
        mem_cache = FormMemory.load() if remember else None

        def on_event(event: dict) -> dict | None:
            if event.get("type") != "fill" or event.get("truncated"):
                return None
            entry = fill.parse_item(event.get("input"), waiting)
            if entry is None:
                return None
            if remember and mem_cache is not None:
                revealed = mem_cache.reveal([entry])
                if not revealed:
                    return None
                entry = revealed[0]
            if "value" not in entry:
                return None
            waiting.pop(entry["id"], None)
            fill.mark_copied([entry], ask)
            streamed.append(entry)
            return {"values": [entry]}

        def done(event: dict) -> dict:
            remaining_ask = list(waiting.values())
            try:
                values, note = fill.parse(event["text"], remaining_ask)
                raw_facts = fill.parse_facts(event["text"]) if remember else []
            except ask_mod.AskError:
                if not streamed:
                    raise
                values, note, raw_facts = [], fill._clip(event["text"], fill._NOTE), []
            learned = 0
            if remember:
                memory = FormMemory.load()  # afresh: the note may have been edited meanwhile
                values = memory.reveal(values)
                learned = memory.learn(raw_facts)
            values = [v for v in values if "value" in v]  # a fact it named, not remembered
            final_values = fill.mark_copied(values, remaining_ask)
            return {"values": known + streamed + final_values, "note": note,
                    "learned": learned}

        def make():
            if not ask:
                return _AllKnown()
            # The first form of a conversation is told what is remembered; later ones have it.
            brief = FormMemory.load().brief(newer=newer_mention) if remember and not session else ""
            extra = {}
            if instruction:
                extra["instruction"] = instruction
            if targeted:
                extra["targeted"] = True
            return fill.start(page, ask, form.get("note"), directory=target,
                              session=session or None, server=server,
                              changed=form.get("changed") is True, memory=brief, **extra)

        started = start_job(filling, make, {"values": list(known), "note": "", "session": session,
                                            "learned": 0}, done, on_event=on_event)
        # How many of the fields sent were taken on: a very long form loses its last.
        return {**started, "fields": len(fields)} if started["ok"] else started

    def keep_answers(form: dict) -> dict:
        """Note what went into a page's fields, for the next time it is filled in."""
        from . import fill
        from .memory import FormMemory, PageAnswers

        page = form.get("page") if isinstance(form.get("page"), dict) else {}
        url = fill._clip(page.get("url"), 1000)
        if not url:
            return {"ok": False, "error": "no page"}
        fields = fill.clean_fields(form.get("fields"))
        def ids(key: str) -> set[str]:
            return {a for a in form.get(key) or [] if isinstance(a, str)}

        filled = [f for f in form.get("filled") or []
                  if isinstance(f, dict) and isinstance(f.get("id"), str) and "value" in f]
        PageAnswers.load().keep(url, fields, filled, ids("asked"), FormMemory.load(),
                                failed=ids("failed"))
        return {"ok": True}

    class Handler(BaseHTTPRequestHandler):
        # Quiet by default (no per-request stderr logging).
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload: dict, code: int = 200):
            self._send(code, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path in ("/", "/index.html"):
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path == "/api/ping":  # who is listening here, and on which indexes
                self._json({"version": __version__, "home": str(index_home().resolve())})
            elif parsed.path == "/api/status":
                self._json(self._status(qs))
            elif parsed.path == "/api/ask":  # poll a question started with POST
                self._json(job_state(asked, qs.get("id", [""])[0]))
            elif parsed.path == "/api/fill":  # poll a web form started with POST
                self._json(job_state(filling, qs.get("id", [""])[0]))
            elif parsed.path == "/api/fill/memory":  # where the form memory is, and its size
                from .memory import FormMemory

                self._json(FormMemory.load().about())
            elif parsed.path == "/api/search":
                self._json(self._search(qs))
            elif parsed.path == "/api/warm":  # open a folder's backends before the first query
                for eng in self._engines(qs):
                    eng.warm()
                self._json({"ok": True})
            elif parsed.path == "/api/open":
                self._json(self._open(qs))
            elif parsed.path == "/api/indexes":
                indexes = list_indexes()
                types = [{"id": tid, "label": label, "exts": list(exts)}
                         for tid, (label, exts) in FILE_TYPES.items()]
                from .ask import dsh_command

                agent = dsh_command() is not None  # answering and form filling need dsh
                self._json(
                    {"indexes": indexes, "default": effective_default(indexes),
                     "types": types, "version": __version__, "ask": agent, "fill": agent}
                )
            elif parsed.path == "/api/index":  # start (re)indexing a folder
                self._json(self._start_index(qs))
            elif parsed.path == "/api/schedule":  # toggle daily reindex for a folder
                self._json(self._set_schedule(qs))
            elif parsed.path == "/api/forget":  # remove a folder's side-car index
                self._json(forget_index((qs.get("dir", [""])[0]).strip()))
            else:
                self._json({"error": "not found"}, code=404)

        # POST also accepts the actions that change state.
        def do_POST(self):
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path == "/api/index":
                self._json(self._start_index(qs))
            elif parsed.path == "/api/ask":
                self._json(self._start_ask(qs))
            elif parsed.path == "/api/ask/cancel":
                self._json(cancel_job(asked))
            elif parsed.path == "/api/fill":
                self._json(self._start_fill(qs))
            elif parsed.path == "/api/fill/cancel":
                self._json(cancel_job(filling))
            elif parsed.path == "/api/fill/kept":  # what went into a page, for next time
                self._json(self._from_extension() or keep_answers(self._body()))
            elif parsed.path == "/api/schedule":
                self._json(self._set_schedule(qs))
            elif parsed.path == "/api/forget":
                self._json(forget_index((qs.get("dir", [""])[0]).strip()))
            else:
                self._json({"error": "not found"}, code=404)

        def _body(self) -> dict:
            """The JSON object a request carries; empty when there is none that parses."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length)) if 0 < length <= _MAX_BODY else None
            except ValueError:
                data = None
            return data if isinstance(data, dict) else {}

        def _from_extension(self) -> dict | None:
            """None for a request from the browser extension's own pages; else a refusal.
            A script on a web page can post here as well (it could not read the result):
            refused, so that no site can set the agent to work, or write what is kept."""
            origin = self.headers.get("Origin")
            if origin and not origin.startswith("chrome-extension://"):
                return {"ok": False, "error": "form filling is for the InfoGrep extension"}
            return None

        def _start_fill(self, qs: dict) -> dict:
            refused = self._from_extension()
            if refused:
                return refused
            return start_fill(
                self._body(),
                qs.get("dir", [None])[0],
                qs.get("scope", [""])[0] == "all",
                qs.get("session", [""])[0],  # continue that conversation
                # As for a question: the agent's searches come back to this server.
                f"http://127.0.0.1:{self.server.server_address[1]}",
            )

        def _start_ask(self, qs: dict) -> dict:
            question = (qs.get("q", [""])[0]).strip()
            if not question:
                return {"ok": False, "error": "empty question"}
            # The agent's searches come back to this server, which has the indexes open.
            server = f"http://127.0.0.1:{self.server.server_address[1]}"
            return start_ask(
                question,
                qs.get("dir", [None])[0],
                qs.get("scope", [""])[0] == "all",
                qs.get("session", [""])[0],  # continue that conversation
                server,
                # The knowledge base is only searched on request.
                qs.get("notes", ["0"])[0] in ("1", "true", "on"),
            )

        def _start_index(self, qs: dict) -> dict:
            full = (qs.get("full", ["0"])[0]).lower() in ("1", "true", "on")
            return start_index((qs.get("dir", [""])[0]).strip(), full=full)

        def _set_schedule(self, qs: dict) -> dict:
            on = (qs.get("on", ["1"])[0]).lower() in ("1", "true", "on")
            at = (qs.get("at", ["03:00"])[0]).strip() or "03:00"
            return set_schedule((qs.get("dir", [""])[0]).strip(), on, at)

        def _open(self, qs: dict) -> dict:
            path = (qs.get("path", [""])[0]).strip()
            if not path:
                return {"ok": False, "error": "no path"}
            # Reveal only files inside a *known* indexed directory or vault (guard against ../).
            from .memory import note_path
            from .retrieval.kb import vault_roots

            real = os.path.realpath(path)
            roots = [os.path.realpath(str(e.config.target_dir)) for e in engines.values()]
            roots += [os.path.realpath(default_dir), *map(os.path.realpath, vault_roots())]
            if real == os.path.realpath(note_path()):  # the form memory, wherever it is kept
                roots.append(real)
            if not any(real == r or real.startswith(r + os.sep) for r in roots):
                return {"ok": False, "error": "path is outside an indexed directory"}
            if not os.path.exists(real):
                return {"ok": False, "error": "file not found"}
            try:
                _reveal_in_file_manager(real)
                return {"ok": True}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        def _status(self, qs: dict) -> dict:
            d = (qs.get("dir", [None])[0])
            eng = engine_for(d)
            # The staleness check walks the whole folder (tens of seconds on a big
            # tree), so it's opt-in: the UI fetches it separately in the background.
            stale = (qs.get("stale", ["0"])[0]).lower() in ("1", "true", "on")
            info = eng.status(check_staleness=stale)
            info["dir"] = str(eng.config.target_dir)
            with state_lock:
                info["indexing"] = jobs.get(str(eng.config.target_dir)) == "running"
            return info

        def _engines(self, qs: dict) -> list[SearchEngine]:
            """The folder(s) a request targets: ``scope=all`` is every indexed folder,
            otherwise ``dir`` (or the server's default)."""
            if qs.get("scope", [""])[0] == "all":
                engines = all_engines()
                if engines:
                    return engines
            return [engine_for(qs.get("dir", [None])[0])]

        def _search(self, qs: dict) -> dict:
            q = (qs.get("q", [""])[0]).strip()
            if not q:
                return {"error": "empty query", "results": []}
            engines = self._engines(qs)
            mode = qs.get("mode", ["hybrid"])[0]
            try:
                k = max(1, min(50, int(qs.get("k", ["10"])[0])))
            except ValueError:
                k = 10
            prf = qs.get("prf", ["0"])[0] in ("1", "true", "on")
            # exclude=kb,dense: retrievers to leave out of a hybrid search.
            exclude = tuple(x for x in qs.get("exclude", [""])[0].split(",") if x)
            # type=pdf: only files of that kind (an id from FILE_TYPES; see /api/indexes),
            # or type=folder: only folders.
            ftype = qs.get("type", [""])[0]
            if ftype and ftype not in FILE_TYPES:
                return {"error": f"unknown file type: {ftype}", "results": []}
            exts = FILE_TYPES[ftype][1] if ftype else ()
            try:
                if len(engines) == 1:
                    out = engines[0].search(
                        mode, q, k=k, prf=prf, exclude=exclude, exts=exts
                    )
                elif prf:
                    return {"error": "query expansion works on one folder at a time",
                            "results": []}
                else:
                    out = search_across(engines, mode, q, k=k, exclude=exclude, exts=exts)
                return {
                    "results": [r.to_dict() for r in out.results],
                    "used": out.used,
                    "skipped": out.skipped,
                }
            except ValueError:
                return {"error": f"unknown mode: {mode}", "results": []}
            except FileNotFoundError as exc:
                return {"error": str(exc), "results": []}
            except Exception as exc:  # surface backend errors to the page, don't crash
                return {"error": f"{type(exc).__name__}: {exc}", "results": []}

    return Handler


class _AllKnown:
    """Stands in for the agent when every field of a page was seen the last time it was
    filled in: it answers at once, with nothing to add."""

    cancelled = False

    def events(self):
        yield {"type": "answer", "text": '{"fields": [], "note": ""}', "sources": []}

    def cancel(self) -> None:
        self.cancelled = True


def _exit_when_parent_dies() -> None:
    """Terminate this server when the process that spawned it is gone.

    The macOS app bundle launches the server as a child and can't guarantee a kill on
    its way out (crash, SIGKILL, plain SIGTERM never reach the app's quit handler), so
    the server watches its parent instead: once reparented (getppid changes), exit.
    """
    import threading
    import time

    ppid = os.getppid()

    def poll() -> None:
        while True:
            if os.getppid() != ppid:
                os._exit(0)
            time.sleep(2.0)

    threading.Thread(target=poll, daemon=True).start()


def serve(
    directory: str | Path,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    exit_with_parent: bool = False,
) -> None:
    directory = Path(directory).expanduser().resolve()
    if exit_with_parent:
        _exit_when_parent_dies()
    handler = _make_handler(directory)
    httpd = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{port}"
    print(f"[infogrep] web UI for {directory}", flush=True)
    print(f"[infogrep] open {url}  (Ctrl-C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[infogrep] stopped.")
    finally:
        httpd.server_close()
