"""Run the local photo library without a renderer, model files or API credentials."""

import argparse
import errno
import os
import socket
from pathlib import Path

import accounts
import library
from aiohttp import web

HOST = "127.0.0.1"
PORT = 8765


def landscape(night=False):
    """Original vector illustrations for the empty library. No external resources."""
    if night:
        sky, horizon, lake, shore = "#101e3b", "#7694b7", "#567aa2", "#152c4a"
        far, middle, near, pine = "#52688b", "#384f72", "#213d55", "#0a2130"
        light, haze = "#fff3ca", "#a6c8fa"
        stars = "".join(
            f'<circle cx="{47 + (i * 173) % 1186}" cy="{24 + (i * 71) % 243}" r="{1 + (i % 7) * 0.21}"/>'
            for i in range(56)
        )
        sky_detail = f'<g fill="{light}" opacity=".8">{stars}</g>'
        orb = '<circle cx="841" cy="192" r="59"/>'
    else:
        sky, horizon, lake, shore = "#79b9be", "#ffd69d", "#92c1b4", "#205860"
        far, middle, near, pine = "#939e94", "#5a8985", "#275e62", "#10383c"
        light, haze = "#fff4c8", "#ffe2a9"
        sky_detail = """<g stroke="#f6edcf" opacity=".52" stroke-width="9" stroke-linecap="round">
          <path d="M150 139h249m-174-17h106m178 85h119m-598 8h123m901-97h217"/>
          </g><g fill="none" stroke="#26555b" stroke-width="4" stroke-linecap="round">
          <path d="M519 131q12-3 22 9 7-12 19-14M568 107q9-2 15 5 5-9 13-10M552 167q8-2 14 5 6-8 14-9"/></g>"""
        orb = '<circle cx="841" cy="244" r="97"/>'
    forest = "".join(
        f'<use href="#pine" transform="translate({x} {y}) scale({(48 + i * 37 % 98) / 100:.2f})"/>'
        for i, (x, y) in enumerate(
            [(i * 19, 459 + i * 5) for i in range(19)]
            + [(1280 - i * 15, 492 + i * 3) for i in range(15)]
        )
    )
    glints = "".join(
        f'<path d="M{841 + ((i * 57) % 140) - 70 - i * 2} {451 + i * 9}h{23 + i * 43 % 119}"/>'
        for i in range(20)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">
    <defs>
      <linearGradient id="sky" x2="0" y2="1">
        <stop stop-color="{sky}"/><stop offset="1" stop-color="{horizon}"/>
      </linearGradient>
      <linearGradient id="lake" x2="0" y2="1">
        <stop stop-color="{lake}"/><stop offset="1" stop-color="{shore}"/>
      </linearGradient>
      <radialGradient id="glow">
        <stop stop-color="{haze}" stop-opacity=".75"/><stop offset="1" stop-color="{haze}" stop-opacity="0"/>
      </radialGradient>
      <path id="pine" d="M0-115-16-68-7-72-23-39-12-42-30-9-4-13-4 0H4V-13L30-9 12-42 23-39 7-72 16-68Z"/>
    </defs>
    <path fill="url(#sky)" d="M0 0h1280v463H0z"/>
    {sky_detail}
    <circle cx="843" cy="228" r="260" fill="url(#glow)"/>
    <g fill="{light}">{orb}</g>
    <path fill="{far}" d="M0 368 220 291 303 320 463 198 554 261 591 254 690 330 791 369 941 284 1014 340 1180 200 1280 293V481H0Z"/>
    <path fill="{light}" opacity=".64" d="M380 261 463 198 544 254 489 236 488 252 454 224 440 249 437 234Z"/>
    <path fill="{middle}" d="M0 232 107 288 210 248 275 296 395 347 529 312 676 381 761 369 899 403 1105 318 1167 320 1280 249V466H0Z"/>
    <path fill="{near}" d="M0 275Q271 320 467 389T752 428Q996 396 1280 334V461H0Z"/>
    <path fill="url(#lake)" d="M0 438h1280v282H0z"/>
    <path fill="{near}" opacity=".29" d="M0 440h510l173 25-92 4 94 26-205-13 83 17-266 23L0 591Zm1280 0H927l73 16-61 25 103 43-37 17 275 30Z"/>
    <g fill="none" stroke="{light}" stroke-width="4" opacity=".53" stroke-linecap="round">{glints}</g>
    <g fill="{pine}">{forest}
      <path d="M0 429Q200 477 330 534L512 558 291 572 376 581 0 611ZM1280 469 1110 512 983 557 1170 566 1101 582 1280 589Z"/>
      <path d="M0 602 226 638 442 679 633 689 753 720H0ZM1280 612 1190 634 1010 688 842 720H1280Z"/>
      <use href="#pine" transform="translate(92 685) scale(3.5)"/>
      <use href="#pine" transform="translate(236 688) scale(2.1)"/>
      <use href="#pine" transform="translate(1177 692) scale(2.7)"/>
    </g></svg>"""


PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark"><title>Studio library</title>
<link rel="stylesheet" href="/preview.css"><script defer src="/preview.js"></script>
</head><body>
<header><div class="brand"><svg viewBox="0 0 32 32" aria-hidden="true">
<rect x="2" y="2" width="28" height="28" rx="8"/><circle cx="21" cy="10" r="3"/>
<path d="m3 22 8-10 8 10 4-5 6 7"/></svg>Studio library</div>
<span class="local">Local preview</span></header>
<main>
<section aria-label="Image viewer">
  <div id="stage"><img id="image" src="/day.svg" alt="Illustrated lake at sunrise"></div>
  <div class="line"><h1 id="title">First light</h1><a id="original" target="_blank" rel="noopener noreferrer" hidden>Open original ↗</a></div>
  <p id="meta">Sample illustration · Morning</p>
  <form id="editor" hidden>
    <div class="fields">
      <label>Name<input name="name" required maxlength="128"></label>
      <label>Type<select name="type" id="type"></select></label>
      <label>Folder<input name="folder" maxlength="320" placeholder="Scenes/Lakes" list="paths"></label>
      <label>Tags<input name="tags" placeholder="Separate tags with commas"></label>
      <label class="wide">Caption<textarea name="caption" rows="2" maxlength="512"></textarea></label>
    </div>
    <datalist id="paths"></datalist>
    <div class="line"><button class="primary" id="save" disabled>Save details</button>
      <button type="button" id="undo" disabled>Discard changes</button></div>
  </form>
  <p id="hint">Try either drawing, or add a photo to edit its details. Your originals stay on this computer.</p>
</section>
<aside aria-label="Library">
  <div class="line"><h2>My photos</h2><span id="count">0 items</span></div>
  <div class="actions">
    <select id="kind" aria-label="Upload type"></select>
    <button class="primary" id="add">＋ Add photos</button>
  </div>
  <input type="file" multiple hidden id="files" accept="image/jpeg,image/png,image/webp">
  <p class="small">JPEG, PNG or WebP · 12 MiB per image</p>
  <p id="status" role="status"></p>
  <div id="browse" hidden>
    <input id="search" type="search" placeholder="Search photos and tags" aria-label="Search photos">
    <select id="folder" aria-label="Filter by folder"></select>
    <div id="tiles" class="tiles"></div>
    <p id="empty" hidden>No matching photos.</p>
  </div>
  <h2>Sample scenes</h2>
  <div id="samples" class="tiles"></div>
  <p class="small">This preview runs without accounts, AI models, a microphone or a camera.</p>
</aside>
</main>
</body></html>"""

CSS = """
:root {color-scheme:dark;--ink:#f3f5ec;--soft:#a9bbb0;--line:#32453c;--mint:#baf2cd;--panel:#17251e}
* {box-sizing:border-box}
[hidden] {display:none!important}
body {margin:auto;padding:30px 4vw 50px;max-width:1480px;background:#0e1914;color:var(--ink);font:15px/1.5 system-ui,sans-serif}
header,.brand,.line,.actions {display:flex;align-items:center;gap:12px}
header,.line {justify-content:space-between}
header {border-bottom:1px solid var(--line);padding-bottom:20px;margin-bottom:30px}
.brand {font-size:19px;font-weight:630;letter-spacing:-.5px}
.brand svg {width:33px;fill:none;stroke:var(--mint);stroke-width:1.7;stroke-linejoin:round}
.local {color:var(--mint);font-size:13px}
.local::before {content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:currentColor;margin-right:7px}
main {display:grid;grid-template-columns:minmax(0,1fr) clamp(290px,28vw,370px);gap:clamp(25px,4vw,64px)}
section,aside,.fields>* {min-width:0}
#stage {border-radius:18px;overflow:hidden;background:#08110e;aspect-ratio:16/9}
#image {display:block;object-fit:contain;width:100%;height:100%}
h1,h2 {font:normal 35px/1.18 Georgia,serif;letter-spacing:-.7px;margin:0;overflow-wrap:anywhere}
h2 {font-size:25px}
.line {margin:16px 0 7px;flex-wrap:wrap}
aside .line {margin:0 0 18px}
p {color:var(--soft);margin:7px 0;overflow-wrap:anywhere}
a,#status {color:var(--mint)}
.small,#count,a {font-size:13px;color:var(--soft)}
a {color:var(--mint);text-underline-offset:4px}
label {display:grid;gap:5px;font-size:13px;color:var(--soft)}
input,select,textarea,button {min-width:0;border:1px solid var(--line);border-radius:11px;background:var(--panel);font:inherit;font-size:14px;color:var(--ink);padding:10px 12px}
input,select,textarea {width:100%;min-height:43px}
textarea {resize:vertical}
button,select {cursor:pointer}
button {font-weight:620}
button:disabled {opacity:.54;cursor:auto}
button:not(:disabled):hover {border-color:var(--mint);filter:brightness(1.08)}
:focus-visible {outline:2px solid #ffd38c;outline-offset:2px}
button.primary {background:var(--mint);border-color:var(--mint);color:#132a1c}
.actions>* {flex:1 1 auto}
.actions select {width:auto}
#browse {display:grid;gap:9px}
#status {font-size:13px;margin-top:9px}
#status.error {color:#ffc6ab}
#status:empty {margin:0}
.tiles {display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,123px),1fr));gap:10px}
#tiles {max-height:365px;overflow:auto;scrollbar-width:thin;padding:3px}
.tiles button {display:block;padding:5px;text-align:left;border-radius:12px;overflow:hidden}
.tiles button[aria-pressed=true] {background:#234932;border-color:var(--mint)}
.tiles img {display:block;border-radius:7px;width:100%;aspect-ratio:1.56;object-fit:cover}
.tiles span {display:block;text-overflow:ellipsis;overflow:hidden;white-space:nowrap;padding:6px 4px 2px;font-size:13px}
aside>h2 {margin:20px 0 14px;border-top:1px solid var(--line);padding-top:20px}
#samples {grid-template-columns:1fr 1fr;margin-bottom:16px}
#browse:not([hidden]) {margin-top:14px}
.fields {display:grid;grid-template-columns:1fr 1fr;gap:12px 16px;margin-top:20px}
.wide {grid-column:1/-1}
@media(max-width:790px) {
 body {padding-top:17px}
 header {margin-bottom:20px;padding-bottom:14px}
 main {grid-template-columns:minmax(0,1fr);gap:25px}
 input,select,textarea {font-size:16px}
 h1 {font-size:29px}
 .brand {font-size:17px;gap:7px}
 .brand svg {width:27px}
 .local {font-size:12px}
 .fields {gap:10px}
}
@media(max-width:370px){.actions{flex-wrap:wrap}.fields{grid-template-columns:1fr}.local::before{display:none}}
"""

SCRIPT = """
'use strict';
const el = id => document.getElementById(id);
const samples = [
  {id:'day',name:'First light',caption:'Morning',url:'/day.svg',sample:true},
  {id:'night',name:'Blue hour',caption:'Moonrise',url:'/night.svg',sample:true}
];
const types = {photo:'Photo',portrait:'Portrait',outfit:'Outfit',scene:'Scene'};
const fields = ['name','type','folder','tags','caption'];
const form = el('editor');
let photos = [], current, dirty = false, busy = false;
for (const [value,label] of Object.entries(types)) {
  el('kind').add(new Option(label,value));
  el('type').add(new Option(label,value));
}
function report(text='',error=false) {
  el('status').textContent = text;
  el('status').classList.toggle('error',error);
}
async function api(path,options={}) {
  const response = await fetch(path,options);
  const data = await response.json();
  if (!response.ok) throw Error(data.error || 'Could not complete this request.');
  return data;
}
function setDirty(value) {
  dirty = value;
  el('save').disabled = el('undo').disabled = !dirty || busy;
}
function lock(value) {
  busy = value;
  for (const field of form.elements) field.disabled = value;
  el('add').disabled = el('kind').disabled = value;
  setDirty(dirty);
}
function tile(p) {
  const button = document.createElement('button');
  const img = document.createElement('img');
  const text = document.createElement('span');
  img.alt = '';
  img.loading = 'lazy';
  img.src = p.url;
  text.textContent = p.name;
  button.type = 'button';
  button.title = p.name;
  button.dataset.id = p.id;
  button.setAttribute('aria-pressed',String(current?.id === p.id));
  button.append(img,text);
  button.onclick = () => {
    if (busy || current?.id === p.id || (dirty && !confirm('Discard unsaved details?'))) return;
    report();
    show(p);
    if (matchMedia('(max-width:790px)').matches) el('stage').scrollIntoView();
  };
  return button;
}
function show(p) {
  current = p;
  setDirty(false);
  el('title').textContent = p.name;
  el('image').alt = p.sample ? 'Mountain lake at ' + p.caption.toLowerCase() : p.name;
  el('image').src = p.url;
  el('hint').hidden = !p.sample;
  el('original').hidden = form.hidden = !!p.sample;
  el('meta').textContent = p.sample ? 'Sample illustration · ' + p.caption :
    [types[p.type],p.width+' × '+p.height,p.folder || 'Unfiled'].join(' · ');
  if (!p.sample) {
    el('original').href = p.url;
    for (const key of fields) {
      form.elements.namedItem(key).value = key === 'tags' ? p.tags.join(', ') : p[key];
    }
  }
  document.querySelectorAll('.tiles button').forEach(button =>
    button.setAttribute('aria-pressed',String(button.dataset.id === p.id)));
}
function filter() {
  const q = el('search').value.trim().toLocaleLowerCase();
  const path = el('folder').value;
  const matches = photos.filter(p =>
    (!path || p.folder === path || p.folder.startsWith(path+'/')) &&
    [p.name,p.caption,p.type,p.folder,...p.tags].join(' ').toLocaleLowerCase().includes(q));
  el('tiles').replaceChildren(...matches.map(tile));
  el('empty').hidden = matches.length > 0;
}
function index() {
  el('count').textContent = photos.length + (photos.length === 1 ? ' item' : ' items');
  el('browse').hidden = photos.length === 0;
  const paths = new Set();
  for (const item of photos) {
    const parts = item.folder.split('/');
    while (parts.length) {
      if (parts[0]) paths.add(parts.join('/'));
      parts.pop();
    }
  }
  el('folder').replaceChildren(new Option('All folders',''));
  el('paths').replaceChildren();
  for (const path of [...paths].sort()) {
    el('folder').add(new Option(path,path));
    el('paths').append(new Option(path,path));
  }
  el('search').value = '';
  filter();
}
async function upload(files) {
  if (!files.length || busy) return;
  if (dirty && !confirm('Discard unsaved details and add photos?')) return;
  lock(true);
  const issues = [];
  let count = 0;
  try {
    for (const file of files) {
      try {
        if (file.size > 12 * 1024 * 1024) throw Error('Choose a file under 12 MiB.');
        report('Saving '+file.name+'…');
        const query = new URLSearchParams({type:el('kind').value,name:file.name});
        const item = await api('/library?'+query,{method:'POST',body:file});
        photos.unshift(item);
        count++;
      } catch (e) {issues.push(file.name+' · '+e.message)}
    }
    if (count) {index();show(photos[0])}
    report(issues.length ? issues.join(' · ') : 'Saved locally.',issues.length > 0);
  } finally {
    el('files').value = '';
    lock(false);
  }
}
form.oninput = () => setDirty(true);
form.onsubmit = async event => {
  event.preventDefault();
  if (!dirty || busy) return;
  const patch = Object.fromEntries(new FormData(form));
  lock(true);
  try {
    const p = await api('/library/'+current.id,{
      method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(patch)
    });
    photos[photos.findIndex(item=>item.id===p.id)] = p;
    index();show(p);
    report('Details saved.');
  } catch (e) {report(e.message,true)}
  finally {lock(false)}
};
el('undo').onclick = () => {show(current);report()};
el('add').onclick = () => el('files').click();
el('files').onchange = () => upload([...el('files').files]);
el('search').oninput = el('folder').onchange = filter;
window.onbeforeunload = event => {
  if (dirty || busy) {event.preventDefault();event.returnValue = true}
};
el('samples').replaceChildren(...samples.map(tile));
show(samples[0]);
lock(true);
api('/library').then(data => {
  photos = data.photos;
  index();
  if (photos.length) show(photos[0]);
}).catch(e => report(e.message,true)).finally(() => lock(false));
"""


def build_app(port, directory):
    """Serve only the preview resources and the shared library routes."""
    host = f"{HOST}:{port}"
    visitor = accounts.Account("preview", directory, preview=True)

    @web.middleware
    async def single_user(request, handler):
        with accounts.scope(visitor):
            return await handler(request)

    pages = {
        "/": ("text/html", PAGE),
        "/preview.js": ("text/javascript", SCRIPT),
        "/preview.css": ("text/css", CSS),
        "/day.svg": ("image/svg+xml", landscape()),
        "/night.svg": ("image/svg+xml", landscape(night=True)),
    }

    async def page(request):
        if request.host != host:
            raise web.HTTPForbidden()
        mime, body = pages[request.path]
        return web.Response(
            text=body,
            content_type=mime,
            headers={
                "Content-Security-Policy": (
                    "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                    "form-action 'self'; base-uri 'none'"
                ),
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    app = web.Application(client_max_size=library.MAX_DATA, middlewares=[single_user])
    for path in pages:
        app.router.add_get(path, page)
    library.install(app, host)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port",
        type=int,
        help="Local port (default 8765 if free, 0 for any free port)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Private library directory (default under the user's local app data)",
    )
    args = parser.parse_args()
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error("Choose a port from 0 to 65535.")
    data_home = Path(
        os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    )
    folder = (args.data_dir or data_home / "studio-library-preview").expanduser()
    if os.name == "posix":
        os.umask(0o077)
    # Bind once so origin checks use the exact port chosen by the OS.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind((HOST, PORT if args.port is None else args.port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE or args.port is not None:
                parser.error("Could not bind the requested port. Try --port 0.")
            listener.bind((HOST, 0))
        port = listener.getsockname()[1]
        web.run_app(build_app(port, folder), sock=listener, access_log=None)


if __name__ == "__main__":
    main()
