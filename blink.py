"""Blink: send files between this PC and your phone over your own hotspot."""
import json, os, secrets, shutil, socket, tempfile, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, quote

PORT = 8765
HERE = Path(__file__).resolve().parent
ROOT = Path.home() / 'Downloads' / 'Blink'
BOX = {'pc': ROOT / 'From phone', 'phone': ROOT / 'To phone'}   # named by who receives
for folder in BOX.values():
    folder.mkdir(parents=True, exist_ok=True)
keyfile = HERE / 'key.txt'
if not keyfile.exists():
    keyfile.write_text(secrets.token_urlsafe(16))
KEY = keyfile.read_text().strip()
phone_seen = 0.0                          # when the phone last checked in
naming = threading.Lock()                 # one upload picks a final name at a time
RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'{p}{i}' for p in ('COM', 'LPT') for i in range(1, 10))}

def cut(text, limit):                     # shorten by bytes without splitting a character
    return text.encode()[:limit].decode(errors='ignore')

def safe_name(raw):
    name = Path(raw.replace('\\', '/')).name
    name = ''.join('_' if c in '<>:"|?*' or ord(c) < 32 else c for c in name)
    name = name.strip(' .')               # no hidden files, no trailing dots
    if not name:
        return ''
    suffix = cut(Path(name).suffix, 20)
    stem = cut(name[:len(name) - len(Path(name).suffix)], 150)
    if stem.split('.')[0].upper() in RESERVED:
        stem = '_' + stem
    return stem + suffix

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))       # sends nothing, just picks the network card
        return s.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()

PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#2438e8"><title>Blink</title>
<style>
:root{--sky:#2438e8;--lid:#1a2ab4;--sun:#ffd23f;--paper:#f3f4fc;--card:#fff;--ink:#0f1348;--soft:#585d8c;--bad:#c22f3d;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--paper:#0c0f30;--card:#181c4a;--ink:#eef0ff;--soft:#a9aedb;--bad:#ff8791;color-scheme:dark}}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.45 ui-rounded,"SF Pro Rounded","Segoe UI Variable Text","Segoe UI",system-ui,sans-serif}
header{background:var(--sky);color:#fff;text-align:center;padding:calc(env(safe-area-inset-top) + 1rem) 1rem 5.5rem;border-radius:0 0 50% 50%/0 0 3rem 3rem}
h1{margin:0;font-size:1.25rem;letter-spacing:-.02em;font-weight:800}
#eye{display:block;width:11rem;margin:.6rem auto;overflow:visible}
.lids{transform-origin:100px 55px;transform:scaleY(.07);transition:transform .35s cubic-bezier(.3,1.5,.5,1)}
.linked .lids{transform:none}
.linked .lids.wink{animation:wink .45s}
@keyframes wink{45%{transform:scaleY(.07)}}
#state{font-size:clamp(1.5rem,6vw,2.2rem);font-weight:800;letter-spacing:-.03em;line-height:1.1;margin:0}
#hint{margin:.4rem auto 0;max-width:22rem;opacity:.85}
main{max-width:62rem;margin:-3.5rem auto 0;padding:0 1rem calc(env(safe-area-inset-bottom) + 2rem);display:grid;gap:1.5rem}
@media(min-width:52rem){main.pc{grid-template-columns:1fr 19rem;align-items:start}main.pc>aside{grid-column:2;grid-row:1}}
main:not(.pc){max-width:34rem}
button,a{font:inherit}button{cursor:pointer}
:focus-visible{outline:3px solid var(--sun);outline-offset:3px}
#send{width:100%;border:0;border-radius:2rem;background:var(--sun);color:#0f1348;padding:2.6rem 1rem;box-shadow:0 .5rem 0 #d6a800;transition:transform .1s,box-shadow .1s}
#send:active{transform:translateY(.35rem);box-shadow:0 .15rem 0 #d6a800}
#send b{display:block;font-size:2rem;font-weight:800;letter-spacing:-.03em}
aside{background:var(--card);border-radius:1.5rem;padding:1.25rem;text-align:center}
#qr{background:#fff;padding:14px;width:max-content;margin:.75rem auto 0;border-radius:1rem}
h2{font-size:1.15rem;margin:1.8rem 0 .6rem}
ul{list-style:none;margin:0;padding:0}
.job{padding:.75rem 0;display:grid;grid-template-columns:1fr auto;gap:.3rem .8rem;overflow-wrap:anywhere}
.job small{grid-column:1;color:var(--soft)}
.job button{grid-row:1/3;grid-column:2;align-self:center;border:2px solid currentColor;background:none;color:inherit;border-radius:2rem;padding:.2rem .9rem}
.job.failed small{color:var(--bad)}
.track{grid-column:1/-1;height:.45rem;border-radius:1rem;background:#8d93c844;overflow:hidden}
.track i{display:block;height:100%;width:100%;background:var(--sky);transform-origin:left;transform:scaleX(0);transition:transform .2s}
@media(prefers-color-scheme:dark){.track i{background:var(--sun)}}
#in{display:grid;grid-template-columns:repeat(auto-fill,minmax(9.5rem,1fr));gap:.75rem}
#in a{display:block;background:var(--card);border-radius:1.1rem;overflow:hidden;color:inherit;text-decoration:none}
.thumb{aspect-ratio:1;display:grid;place-items:center;background:var(--lid);color:var(--sun);font-weight:800;font-size:1.5rem}
.thumb img{width:100%;height:100%;object-fit:cover}
.meta{display:block;padding:.55rem .7rem}
.meta span{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.meta small{color:var(--soft)}
.empty{color:var(--soft);margin:0}
#veil{position:fixed;inset:0;background:#2438e8ee;color:#fff;display:grid;place-items:center;font-size:2rem;font-weight:800;border:.6rem dashed var(--sun);pointer-events:none;text-align:center}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
<header id="head">
<h1>Blink</h1>
<svg id="eye" viewBox="0 0 200 110" aria-hidden="true"><g class="lids">
<path d="M4 55Q100-45 196 55Q100 155 4 55Z" fill="#fff"/><circle cx="100" cy="55" r="33" fill="#ffd23f"/><circle cx="100" cy="55" r="15" fill="#0f1348"/><circle cx="110" cy="45" r="6" fill="#fff"/></g></svg>
<p id="state" role="status">Opening…</p><p id="hint"></p>
</header>
<main id="main">
<div>
<button id="send"><b id="label">Send files</b><span id="sub">Photos, videos, documents</span></button>
<input id="pick" type="file" multiple hidden>
<ul id="out" aria-label="Transfers"></ul>
<h2 id="title">Received</h2><p class="empty" id="empty"></p><ul id="in"></ul>
</div>
<aside id="pair" hidden><strong>Link your phone</strong><div id="qr"></div>
<p>Connect this PC to your phone’s hotspot, then scan with the phone’s camera.</p></aside>
</main>
<div id="veil" hidden>Drop to send to your phone</div>
<script src="/qrcode.min.js"></script>
<script>
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const key = new URLSearchParams(location.search).get('k');
const me = ['localhost','127.0.0.1'].includes(location.hostname) ? 'pc' : 'phone';
const other = me === 'pc' ? 'phone' : 'pc';
const api = (path, q) => path + '?' + new URLSearchParams({k: key, ...q});
const size = n => n < 1e3 ? n + ' B' : n < 1e6 ? (n/1e3).toFixed(0) + ' KB' : n < 1e9 ? (n/1e6).toFixed(1) + ' MB' : (n/1e9).toFixed(2) + ' GB';
if (me === 'pc') {
  $('main').className = 'pc';
  new QRCode($('qr'), {text: PHONE_URL, width: 200, height: 200});
  $('title').textContent = 'From your phone';
  $('empty').textContent = 'Nothing yet. Files you send from your phone show up here and in Downloads\\Blink.';
} else {
  $('title').textContent = 'From your PC';
  $('empty').textContent = 'Nothing yet. Drop a file on the Blink page on your PC.';
}
const lids = document.querySelector('.lids');
function wink() { lids.classList.remove('wink'); void lids.getBoundingClientRect(); lids.classList.add('wink'); }

function link(state, hint, on) {
  $('head').classList.toggle('linked', on);
  $('state').textContent !== state && ($('state').textContent = state);
  $('hint').textContent = hint;
}

let chain = Promise.resolve();
function send(files) { for (const file of files) queue(file); }
function queue(file) {
  const name = el('span', {textContent: file.name}), info = el('small', {textContent: 'Waiting'});
  const fill = el('i'), stop = el('button', {textContent: 'Cancel'});
  const li = el('li', {className: 'job'}, name, info, stop, el('div', {className: 'track'}, fill));
  $('out').prepend(li);
  let x, cancelled = false;
  const fail = why => {
    li.classList.add('failed'); info.textContent = why; stop.textContent = 'Retry';
    stop.onclick = () => { li.remove(); queue(file); };
  };
  stop.onclick = () => { cancelled = true; x ? x.abort() : fail('Cancelled'); };
  chain = chain.then(() => new Promise(done => {
    if (cancelled) return done();
    const began = Date.now();
    x = new XMLHttpRequest();
    x.open('POST', api('/send', {to: other, name: file.name}));
    x.upload.onprogress = e => {
      fill.style.transform = 'scaleX(' + e.loaded / e.total + ')';
      const rate = e.loaded / Math.max((Date.now() - began) / 1000, .1);
      info.textContent = size(e.loaded) + ' of ' + size(e.total) + ', ' + Math.ceil((e.total - e.loaded) / rate) + ' s left';
    };
    x.onload = () => {
      if (x.status !== 200) return fail('Not sent. Check that Blink is running, then retry.');
      fill.style.transform = 'none'; stop.remove(); wink();
      info.textContent = (me === 'pc' ? 'Ready on your phone, ' : 'Sent to your PC, ') + size(file.size);
    };
    x.onerror = () => fail('Connection lost. Retry when linked again.');
    x.onabort = () => fail('Cancelled');
    x.onloadend = done;
    x.send(file);
  }));
}
$('send').onclick = () => $('pick').click();
$('pick').onchange = e => { send(e.target.files); e.target.value = ''; };
let depth = 0;
const hasFiles = e => e.dataTransfer.types.includes('Files');
addEventListener('dragenter', e => { if (hasFiles(e)) { depth++; $('veil').hidden = false; } });
addEventListener('dragleave', e => { if (hasFiles(e) && --depth <= 0) $('veil').hidden = true; });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => { e.preventDefault(); depth = 0; $('veil').hidden = true; send(e.dataTransfer.files); });
if (me === 'pc') { $('label').textContent = 'Send to phone'; $('sub').textContent = 'Drop files anywhere, or click to choose'; }
else { $('veil').textContent = 'Drop to send'; }

function tile(f) {
  const ext = (f.name.includes('.') ? f.name.split('.').pop() : 'file').slice(0, 5);
  const url = api('/get', {to: me, name: f.name});
  const thumb = el('div', {className: 'thumb', textContent: ext});
  if (/^(jpe?g|png|gif|webp|heic)$/i.test(ext)) {
    const img = el('img', {src: url, alt: '', loading: 'lazy'});
    img.onerror = () => thumb.textContent = ext;
    thumb.replaceChildren(img);
  }
  const a = el('a', {href: url, download: f.name, title: 'Save ' + f.name}, thumb,
    el('span', {className: 'meta'}, el('span', {textContent: f.name}), el('small', {textContent: size(f.size) + ', save'})));
  return el('li', {}, a);
}
let shown = null, count = 0;
async function refresh() {
  try {
    const r = await fetch(api('/list', {to: me}), {cache: 'no-store'});
    if (r.status === 403) link('Scan again', 'This link is out of date. Scan the code on your PC.', false);
    else {
      const files = await r.json(), on = me === 'phone' || r.headers.get('X-Phone') === '1';
      if (me === 'pc') $('pair').hidden = on;
      if (me === 'pc') $('main').className = on ? '' : 'pc';
      on ? link('Linked', me === 'pc' ? 'Your phone is watching.' : 'Your PC is ready.', true)
         : link('Waiting for your phone', 'Scan the code to open the eye.', false);
      const text = JSON.stringify(files);
      if (text !== shown) {
        if (shown !== null && files.length > count) wink();
        shown = text; count = files.length;
        $('empty').hidden = count > 0;
        $('in').replaceChildren(...files.map(tile));
      }
    }
  } catch { link('Lost the PC', 'Keep the Blink window open and stay on the hotspot.', false); }
  setTimeout(refresh, 2000);
}
refresh();
</script></html>
"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body=b'', kind='text/plain', code=200, extra=()):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        for header in extra:
            self.send_header(*header)
        self.end_headers()
        self.wfile.write(body)

    def query(self):
        url = urlsplit(self.path)
        return url.path, {k: v[0] for k, v in parse_qs(url.query).items()}

    def do_GET(self):
        global phone_seen
        path, q = self.query()
        if path == '/qrcode.min.js':
            return self.reply((HERE / 'qrcode.min.js').read_bytes(), 'text/javascript')
        if q.get('k') != KEY or (path != '/' and q.get('to') not in BOX):
            return self.reply(b'Scan the code on your PC.', code=403)
        if path == '/':
            url = f'http://{lan_ip()}:{PORT}/?k={KEY}'
            page = PAGE.replace('PHONE_URL', json.dumps(url))
            return self.reply(page.encode(), 'text/html; charset=utf-8')
        folder = BOX[q['to']]
        if path == '/list':
            files = sorted((p for p in folder.iterdir() if p.is_file() and not p.name.startswith('.blink-')),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            if q['to'] == 'phone':
                phone_seen = time.time()
            here = '1' if time.time() - phone_seen < 8 else '0'
            data = [{'name': p.name, 'size': p.stat().st_size} for p in files]
            return self.reply(json.dumps(data).encode(), 'application/json', extra=[('X-Phone', here)])
        file = folder / Path(q.get('name', '')).name
        if path != '/get' or not file.is_file():
            return self.reply(b'Not found', code=404)
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Length', str(file.stat().st_size))
        self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(file.name))
        self.end_headers()
        with file.open('rb') as f:
            shutil.copyfileobj(f, self.wfile)

    def do_POST(self):
        path, q = self.query()
        name = safe_name(q.get('name', ''))
        if q.get('k') != KEY or path != '/send' or q.get('to') not in BOX or not name:
            return self.reply(code=403)
        folder = BOX[q['to']]
        fd, temp = tempfile.mkstemp(prefix='.blink-', suffix='.tmp', dir=folder)  # unique per upload
        temp = Path(temp)
        try:
            left = int(self.headers['Content-Length'])
            with os.fdopen(fd, 'wb') as f:
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        return                # sender went away
                    f.write(chunk)
                    left -= len(chunk)
            with naming:
                target, n = folder / name, 1
                while target.exists():        # never overwrite
                    target = folder / f'{Path(name).stem} ({n}){Path(name).suffix}'
                    n += 1
                temp.chmod(0o644)
                temp.rename(target)
        except ConnectionError:
            return
        finally:
            temp.unlink(missing_ok=True)      # already gone if the upload succeeded
        self.reply(b'ok')

if __name__ == '__main__':
    for folder in BOX.values():               # leftovers from a window closed mid-upload
        for leftover in folder.glob('.blink-*.tmp'):
            leftover.unlink(missing_ok=True)
    server = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    print('Blink is running. Keep this window open. Files are in', ROOT)
    webbrowser.open(f'http://localhost:{PORT}/?k={KEY}')
    server.serve_forever()
