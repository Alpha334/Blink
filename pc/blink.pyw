"""Blink: send files between this PC and your phone over your own hotspot."""
import hmac, json, os, re, secrets, shutil, socket, sys, tempfile, threading, time, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, quote

PORT = 8765
HERE = Path(__file__).resolve().parent     # program files
DATA = HERE                                # key, approved devices, log
if getattr(sys, 'frozen', False):          # packaged app: HERE is temporary
    DATA = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'Blink'
    DATA.mkdir(parents=True, exist_ok=True)
if sys.stderr is None:                    # no window, so write errors to a file
    sys.stderr = sys.stdout = open(DATA / 'blink-log.txt', 'a', encoding='utf-8', buffering=1)
ANDROID = Path('/storage/emulated/0/Download').is_dir()    # a phone is doing the PC's job
ROOT = (Path('/storage/emulated/0/Download') if ANDROID else Path.home() / 'Downloads') / 'Blink'
BOX = {'pc': ROOT / 'From phone', 'phone': ROOT / 'To phone'}   # named by who receives
for folder in BOX.values():
    folder.mkdir(parents=True, exist_ok=True)
keyfile = DATA / 'key.txt'
if not keyfile.exists():
    keyfile.write_text(secrets.token_urlsafe(16))
KEY = keyfile.read_text().strip()
phone_seen = 0.0                          # when the phone last checked in
devfile = DATA / 'devices.json'          # phones you have approved or blocked
devices = json.loads(devfile.read_text()) if devfile.exists() else {}
devlock = threading.Lock()

MAX_FILE, MAX_BOX, MIN_FREE = 4 * 10**9, 20 * 10**9, 5 * 10**8
reserved = 0                              # bytes of uploads still arriving
def good(k):
    return hmac.compare_digest((k or '').encode(), KEY.encode())

def set_device(dev, status=None):         # status None forgets the device
    with devlock:
        if status is None:
            devices.pop(dev, None)
        elif dev in devices:
            devices[dev]['status'] = status
        devfile.write_text(json.dumps(devices))

naming = threading.Lock()                 # one upload picks a final name at a time
RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'{p}{i}' for p in ('COM', 'LPT') for i in range(1, 10))}

notes = {'pc': [], 'phone': []}            # text and links, forgotten when Blink quits
note_id = 0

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
#send:disabled{opacity:.4}.acts{grid-row:1/3;grid-column:2;align-self:center;display:flex;gap:.4rem}
.job .acts button{grid-row:auto;grid-column:auto}
.compose{margin-top:1.2rem;display:grid;grid-template-columns:1fr auto;gap:.5rem}.compose small{grid-column:1/-1}
textarea{font:inherit;width:100%;border-radius:1rem;border:2px solid #8d93c866;background:var(--card);color:var(--ink);padding:.6rem .8rem;resize:vertical}
.compose button,.clear button,.note button{border:2px solid currentColor;background:none;color:inherit;border-radius:2rem;padding:.3rem .9rem}
.clear{display:flex;gap:.5rem;margin:.8rem 0;flex-wrap:wrap}
.note{display:flex;gap:.8rem;align-items:center;background:var(--card);border-radius:1.1rem;padding:.7rem .9rem;margin-bottom:.6rem}
.note>:first-child{flex:1;min-width:0;white-space:pre-wrap;overflow-wrap:anywhere;color:inherit}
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
<div class="compose"><textarea id="text" rows="2" maxlength="10000" aria-label="Text or link" placeholder="Type or paste text or a link"></textarea>
<button id="sendtext">Send text</button><small id="textstate" role="status"></small></div>
<div class="clear" id="clear" hidden><button data-box="phone">Clear phone list</button><button data-box="pc">Clear received</button></div>
<ul id="devices" aria-label="Devices"></ul>
<ul id="out" aria-label="Transfers"></ul>
<h2 id="title">Received</h2><ul id="notes"></ul><p class="empty" id="empty"></p><ul id="in"></ul>
</div>
<aside id="pair" hidden><strong>Link your phone</strong><div id="qr"></div>
<p>Connect this PC to your phone’s hotspot, then scan with the phone’s camera.</p></aside>
</main>
<p style="text-align:center"><button id="quit" hidden>Quit Blink</button> <button id="reset" hidden>Reset link</button> <button id="leave" hidden>Disconnect this phone</button></p>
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
addEventListener('paste', e => {
  if (me !== 'pc' || $('main').hidden) return;
  const files = [...e.clipboardData.files];
  if (!files.length) return;
  e.preventDefault();
  const t = new Date(), two = n => String(n).padStart(2, '0');
  const stamp = [t.getFullYear(), two(t.getMonth() + 1), two(t.getDate())].join('-') + ' ' + [t.getHours(), t.getMinutes(), t.getSeconds()].map(two).join('.');
  send(files.map(f => f.name === 'image.png' ? new File([f], 'Pasted ' + stamp + '.png', {type: f.type}) : f));
});
$('pick').onchange = e => { send(e.target.files); e.target.value = ''; };
let depth = 0;
const hasFiles = e => e.dataTransfer.types.includes('Files');
addEventListener('dragenter', e => { if (hasFiles(e)) { depth++; $('veil').hidden = false; } });
addEventListener('dragleave', e => { if (hasFiles(e) && --depth <= 0) $('veil').hidden = true; });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => { e.preventDefault(); depth = 0; $('veil').hidden = true; send(e.dataTransfer.files); });
if (me === 'pc') { $('label').textContent = 'Send to phone'; $('sub').textContent = 'Drop or paste with Ctrl+V, or click to choose'; }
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
let shown = null, count = 0, lastNote = 0, stopped = false;
if (me === 'pc') {
  $('quit').hidden = false; $('reset').hidden = false;
  $('reset').onclick = async () => {
    if (!confirm('Make a new link? Every phone is removed and must scan and be approved again.')) return;
    const r = await post('/reset', {});
    if (r.ok) location.replace('/?k=' + await r.text());
  };
  $('quit').onclick = async () => {
    try { if (!(await fetch(api('/quit', {}), {method: 'POST'})).ok) return; } catch { return; }
    stopped = true; $('main').hidden = $('quit').hidden = true;
    link('Blink is closed', 'You can close this tab.', false);
  };
}
const post = (path, q) => fetch(api(path, q), {method: 'POST'});
let devShown = '';
function copy(text, button) {      // works without https
  const box = el('textarea', {value: text});
  document.body.append(box); box.select();
  button.textContent = document.execCommand('copy') ? 'Copied' : 'Press and hold to copy';
  box.remove();
}
function note(n) {
  const link = /^https?:\/\/\S+$/i.test(n.text);
  const body = link ? el('a', {href: n.text, textContent: n.text, target: '_blank', rel: 'noopener noreferrer'}) : el('span', {textContent: n.text});
  const button = el('button', {textContent: 'Copy'});
  button.onclick = () => copy(n.text, button);
  return el('li', {className: 'note'}, body, button);
}
$('sendtext').onclick = async () => {
  const text = $('text').value.trim();
  if (!text) return;
  try {
    const r = await fetch(api('/note', {to: other}), {method: 'POST', body: text});
    if (!r.ok) throw 0;
    $('text').value = ''; $('textstate').textContent = 'Sent'; wink();
  } catch { $('textstate').textContent = 'Not sent. Check you are linked, then try again.'; }
};
if (me === 'pc') {
  $('clear').hidden = false;
  for (const b of $('clear').children) b.onclick = async () => {
    const what = b.dataset.box === 'phone' ? 'everything listed on the phone' : 'everything received from the phone';
    if (!confirm('Clear ' + what + '? Files move to Downloads\\Blink\\Cleared.')) return;
    try { await post('/clear', {to: b.dataset.box}); } catch {}
  };
}
async function showDevices() {
  const list = await (await fetch(api('/devices', {}), {cache: 'no-store'})).json();
  const text = JSON.stringify(list);
  if (text === devShown) return;
  devShown = text;
  $('devices').replaceChildren(...list.map(d => {
    const button = (label, action) => el('button', {textContent: label, onclick: () => post('/decide', {id: d.id, action})});
    const note = d.status === 'pending' ? 'Wants to connect. Check the code matches.' : d.status === 'approved' ? 'Allowed' : 'Blocked';
    const actions = d.status === 'pending' ? [button('Allow', 'approved'), button('Block', 'blocked')]
      : d.status === 'approved' ? [button('Disconnect', 'blocked')] : [button('Allow again', 'approved')];
    return el('li', {className: 'job'}, el('span', {textContent: d.name + ' ' + d.code}), el('small', {textContent: note}),
      el('div', {className: 'acts'}, ...actions));
  }));
}
function leave() {
  stopped = true; $('main').hidden = $('leave').hidden = true;
  link('Disconnected', 'Scan the code on the PC to ask to connect again.', false);
}
$('leave').onclick = async () => { try { if ((await post('/leave', {})).ok) leave(); } catch {} };
async function refresh() {
  if (stopped) return;
  try {
    const r = await fetch(api('/list', {to: me}), {cache: 'no-store'});
    if (me === 'pc') await showDevices();
    else {
      $('send').disabled = !r.ok; $('leave').hidden = r.status === 403;
      $('sendtext').disabled = !r.ok;
      if (!r.ok) { $('notes').replaceChildren(); $('in').replaceChildren(); $('empty').hidden = true; shown = null; }
    }
    if (r.status === 401) {
      const d = await r.json();
      if (d.status === 'pending') link('Waiting for approval', 'On your PC, allow the device with code ' + d.code + '.', false);
      else if (d.status === 'blocked') link('Disconnected', 'The PC has disconnected this device.', false);
      else link('Scan again', 'Scan the code on your PC to ask to connect.', false);
    }
    else if (r.status === 403) link('Scan again', 'This link is out of date. Scan the code on your PC.', false);
    else {
      const {files, notes} = await r.json(), on = me === 'phone' || r.headers.get('X-Phone') === '1';
      if (me === 'pc') $('pair').hidden = on;
      if (me === 'pc') $('main').className = on ? '' : 'pc';
      on ? link('Linked', me === 'pc' ? 'Your phone is watching.' : 'Your PC is ready.', true)
         : link('Waiting for your phone', 'Scan the code to open the eye.', false);
      const text = JSON.stringify([files, notes]);
      if (text !== shown) {
        const newest = notes[0]?.id || 0;
        if (shown !== null && (files.length > count || newest > lastNote)) wink();
        lastNote = newest;
        $('notes').replaceChildren(...notes.map(note));
        shown = text; count = files.length;
        $('empty').hidden = count > 0 || notes.length > 0;
        $('in').replaceChildren(...files.map(tile));
      }
    }
  } catch { if (!stopped) link('Lost the PC', 'Keep the Blink window open and stay on the hotspot.', false); }
  setTimeout(refresh, 2000);
}
refresh();
</script></html>
"""

# wording for when the "PC" is really a phone
PHONE_HOST = [
    ('Ready on your phone, ', 'Ready on the other phone, '), ('Sent to your PC, ', 'Sent to the host phone, '),
    ('Link your phone', 'Link the other phone'),
    ('Connect this PC to your phone’s hotspot, then scan with the phone’s camera.', 'Put both phones on one hotspot, then scan with the other phone’s camera.'),
    ('From your phone', 'From the other phone'), ('From your PC', 'From the host phone'),
    ('show up here and in Downloads\\\\Blink.', 'show up here and in Download/Blink.'),
    ('you send from your phone', 'sent from the other phone'),
    ('Drop a file on the Blink page on your PC.', 'Send a file from the host phone.'),
    ('Send to phone', 'Send to other phone'), ('Drop or paste with Ctrl+V, or click to choose', 'Photos, videos, documents'),
    ('Your phone is watching.', 'The other phone is watching.'), ('Your PC is ready.', 'The host phone is ready.'),
    ('Waiting for your phone', 'Waiting for the other phone'), ('Lost the PC', 'Lost the host phone'),
    ('Keep the Blink window open and stay on the hotspot.', 'Keep Blink running and both phones on the hotspot.'),
    ('On your PC, allow', 'On the host phone, allow'), ('The PC has disconnected', 'The host phone has disconnected'),
    ('Scan the code on your PC', 'Scan the code on the host phone'), ('Scan the code on the PC', 'Scan the code on the host phone'),
    ('Clear phone list', 'Clear their list'), ('listed on the phone', 'listed on the other phone'), ('received from the phone', 'received from the other phone'),
]

class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def setup(self):
        super().setup()
        self.deadline = threading.Timer(15, self.drop)   # headers must arrive quickly
        self.deadline.daemon = True
        self.deadline.start()

    def drop(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def parse_request(self):
        ok = super().parse_request()
        self.deadline.cancel()
        if ok and not re.fullmatch(r'(localhost|\d+(\.\d+){3})(:\d+)?', self.headers.get('Host', '')):
            self.send_error(403)
            return False
        return ok

    def finish(self):
        self.deadline.cancel()
        super().finish()

    def end_headers(self):
        for header in (('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer'),
                       ('Cache-Control', 'no-store'), ('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")):
            self.send_header(*header)
        super().end_headers()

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

    def is_pc(self):
        return self.client_address[0] == '127.0.0.1'

    def device(self):
        for part in self.headers.get('Cookie', '').split(';'):
            name, _, value = part.strip().partition('=')
            if name == 'blink_dev':
                return value
        return ''

    def approved(self):
        return devices.get(self.device(), {}).get('status') == 'approved'

    def refuse(self):                        # tell an unapproved phone where it stands
        info = devices.get(self.device(), {'status': 'gone', 'code': ''})
        self.reply(json.dumps(info).encode(), 'application/json', code=401)

    def query(self):
        url = urlsplit(self.path)
        return url.path, {k: v[0] for k, v in parse_qs(url.query).items()}

    def do_GET(self):
        global phone_seen
        path, q = self.query()
        if path == '/qrcode.min.js':
            return self.reply((HERE / 'qrcode.min.js').read_bytes(), 'text/javascript')
        if not good(q.get('k')) or (path not in ('/', '/devices') and q.get('to') not in BOX):
            return self.reply(b'Scan the code on your PC.', code=403)
        if path == '/':
            url = f'http://{lan_ip()}:{PORT}/?k={KEY}'
            page = PAGE.replace('PHONE_URL', json.dumps(url))
            extra = []
            if not self.is_pc():
                dev = self.device()
                with devlock:
                    waiting = sum(d['status'] == 'pending' for d in devices.values())
                    if dev not in devices and waiting < 10:
                        dev = secrets.token_hex(16)
                        agent = self.headers.get('User-Agent', '')
                        kind = next((k for k in ('iPhone', 'iPad', 'Android', 'Windows', 'Mac') if k in agent), 'Device')
                        devices[dev] = {'name': kind, 'code': dev[:4].upper(), 'status': 'pending'}
                        devfile.write_text(json.dumps(devices))
                        extra = [('Set-Cookie', f'blink_dev={dev}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict')]
            if ANDROID:
                for old, new in PHONE_HOST:
                    page = page.replace(old, new)
            return self.reply(page.encode(), 'text/html; charset=utf-8', extra=extra)
        if path == '/devices':
            if not self.is_pc():
                return self.reply(code=403)
            with devlock:
                data = [{'id': i, **d} for i, d in devices.items()]
            return self.reply(json.dumps(data).encode(), 'application/json')
        if not self.is_pc():
            if not self.approved():
                return self.refuse()
            if q['to'] != 'phone':
                return self.reply(code=403)
        folder = BOX[q['to']]
        if path == '/list':
            files = sorted((p for p in folder.iterdir() if p.is_file() and not p.name.startswith('.blink-')),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            if not self.is_pc():
                phone_seen = time.time()
            here = '1' if time.time() - phone_seen < 8 else '0'
            data = {'files': [{'name': p.name, 'size': p.stat().st_size} for p in files], 'notes': notes[q['to']]}
            return self.reply(json.dumps(data).encode(), 'application/json', extra=[('X-Phone', here)])
        file = folder / Path(q.get('name', '')).name
        if path != '/get' or file.name.startswith('.') or not file.is_file():
            return self.reply(b'Not found', code=404)
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Length', str(file.stat().st_size))
        self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(file.name))
        self.end_headers()
        with file.open('rb') as f:
            shutil.copyfileobj(f, self.wfile)

    def do_POST(self):
        global phone_seen, note_id, reserved, KEY
        path, q = self.query()
        if not good(q.get('k')):
            return self.reply(code=403)
        if path == '/reset' and self.is_pc():
            with devlock:
                devices.clear()
                devfile.write_text('{}')
                KEY = secrets.token_urlsafe(16)
                keyfile.write_text(KEY)
            notes['pc'], notes['phone'], phone_seen = [], [], 0.0
            return self.reply(KEY.encode())
        if path == '/note' and q.get('k') == KEY and q.get('to') in BOX:
            length = int(self.headers.get('Content-Length', 0))
            if not self.is_pc() and (q['to'] != 'pc' or not self.approved()):
                return self.reply(code=403)
            if not 0 < length <= 40000:
                return self.reply(code=413)
            text = self.rfile.read(length).decode(errors='replace').strip()
            if text:
                with naming:
                    note_id += 1
                    notes[q['to']] = [{'id': note_id, 'text': text}, *notes[q['to']]][:30]
            return self.reply(b'ok')
        if path == '/clear' and q.get('k') == KEY and self.is_pc() and q.get('to') in BOX:
            with naming:
                notes[q['to']] = []
                old = [p for p in BOX[q['to']].iterdir() if p.is_file() and not p.name.startswith('.blink-')]
                if old:
                    aside = ROOT / 'Cleared' / time.strftime('%Y-%m-%d %H%M%S')
                    aside.mkdir(parents=True, exist_ok=True)
                    for p in old:
                        target, n = aside / p.name, 1
                        while target.exists():
                            target, n = aside / f'{p.stem} ({n}){p.suffix}', n + 1
                        try:
                            p.rename(target)
                        except OSError:       # file is open somewhere; leave it
                            pass
            return self.reply(b'ok')
        if path == '/decide' and q.get('k') == KEY and self.is_pc():
            action = q.get('action')
            if action in ('approved', 'blocked'):
                set_device(q.get('id'), action)
                phone_seen = 0.0
            return self.reply(b'ok')
        if path == '/leave' and q.get('k') == KEY:
            if devices.get(self.device(), {}).get('status') != 'blocked':
                set_device(self.device())
            phone_seen = 0.0
            return self.reply(b'ok')
        if path == '/quit' and q.get('k') == KEY and self.client_address[0] == '127.0.0.1':
            self.reply(b'ok')
            return threading.Thread(target=self.server.shutdown).start()
        name = safe_name(q.get('name', ''))
        if path != '/send' or q.get('to') not in BOX or not name:
            return self.reply(code=403)
        if not self.is_pc() and (q['to'] != 'pc' or not self.approved()):
            self.close_connection = True
            return self.reply(code=403)
        folder = BOX[q['to']]
        size = self.headers.get('Content-Length', '')
        if not size.isdigit() or int(size) > MAX_FILE:
            return self.reply(code=413)
        size = int(size)
        with naming:
            used = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
            if used + size > MAX_BOX or shutil.disk_usage(folder).free - reserved - size < MIN_FREE:
                return self.reply(code=507)
            reserved += size
        fd, temp = tempfile.mkstemp(prefix='.blink-', suffix='.tmp', dir=folder)  # unique per upload
        temp = Path(temp)
        try:
            left = size
            with os.fdopen(fd, 'wb') as f:
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        return                # sender went away
                    f.write(chunk)
                    left -= len(chunk)
            if not self.is_pc() and not self.approved():
                return self.reply(code=403)   # disconnected during the upload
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
            with naming:
                reserved -= size
        self.reply(b'ok')

def alert(message):
    print(message, file=sys.stderr)
    if os.name == 'nt':
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, 'Blink', 0x10)

def already_running():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(f'http://127.0.0.1:{PORT}/?k={KEY}', timeout=2).status == 200
    except OSError:
        return False

class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != 'nt'    # on Windows this would let two copies run
    daemon_threads = True
    active, lock = {}, threading.Lock()

    def process_request(self, request, address):
        ip = address[0]
        if ip != '127.0.0.1':                 # this computer is never locked out
            with self.lock:
                if self.active.get(ip, 0) >= 12 or sum(self.active.values()) >= 48:
                    return self.shutdown_request(request)
                self.active[ip] = self.active.get(ip, 0) + 1
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            with self.lock:
                if address[0] in self.active:
                    self.active[address[0]] -= 1
                    if not self.active[address[0]]:
                        del self.active[address[0]]

if __name__ == '__main__':
    page = f'http://127.0.0.1:{PORT}/?k={KEY}'
    if already_running():
        webbrowser.open(page)
        raise SystemExit
    for folder in BOX.values():               # leftovers from a copy closed mid-upload
        for leftover in folder.glob('.blink-*.tmp'):
            leftover.unlink(missing_ok=True)
    try:
        server = Server(('0.0.0.0', PORT), Handler)
    except OSError as error:
        alert(f'Blink could not start because port {PORT} is unavailable.\n\n'
              'Another program, or an older copy of Blink, may be using it. '
              'Restart your PC and try again.\n\n' + str(error))
        raise SystemExit(1)
    webbrowser.open(page)
    print('Blink is running. On this phone, open:', page, flush=True)
    server.serve_forever()
    server.server_close()
