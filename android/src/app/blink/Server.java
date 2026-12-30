package app.blink;
import java.io.*;
import java.net.*;
import java.security.SecureRandom;
import java.text.SimpleDateFormat;
import java.util.*;

public class Server {
    static final int PORT = 8765;
    final File root, data; final byte[] page, qr; final Runnable quit; volatile String key;
    static final long MAX_FILE = 4000000000L, MAX_BOX = 20000000000L, MIN_FREE = 500000000L;
    long reserved; final Map<String,Integer> active = new HashMap<String,Integer>();
    synchronized boolean enter(String ip) { int all = 0; for (int n : active.values()) all += n; int mine = active.containsKey(ip) ? active.get(ip) : 0; if (mine >= 12 || all >= 48) return false; active.put(ip, mine + 1); return true; }
    synchronized void exit(String ip) { if (active.containsKey(ip)) { int n = active.get(ip) - 1; if (n > 0) active.put(ip, n); else active.remove(ip); } }
    synchronized boolean reserve(File folder, long size) { long used = 0; File[] all = folder.listFiles(); if (all != null) for (File f : all) used += f.length(); if (used + size > MAX_BOX || folder.getUsableSpace() - reserved - size < MIN_FREE) return false; reserved += size; return true; }
    final Map<String,String[]> devices = new LinkedHashMap<String,String[]>(); // id -> name, code, status
    final Map<String,List<String>> notes = new HashMap<String,List<String>>();
    int noteId; volatile long seen; ServerSocket socket;

    public Server(File root, File data, byte[] page, byte[] qr, Runnable quit) throws IOException {
        this.root = root; this.data = data; this.page = page; this.qr = qr; this.quit = quit;
        notes.put("pc", new ArrayList<String>()); notes.put("phone", new ArrayList<String>());
        box("pc").mkdirs(); box("phone").mkdirs(); data.mkdirs();
        String k = read(new File(data, "key.txt")).trim();
        if (k.isEmpty()) { k = token(); write(new File(data, "key.txt"), k); }
        key = k;
        for (String line : read(new File(data, "devices.txt")).split("\n")) {
            String[] p = line.split("\t");
            if (p.length == 4) devices.put(p[0], new String[]{p[1], p[2], p[3]});
        }
    }
    File box(String to) { return new File(root, to.equals("pc") ? "From phone" : "To phone"); }
    static String token() { byte[] b = new byte[16]; new SecureRandom().nextBytes(b); StringBuilder s = new StringBuilder(); for (byte x : b) s.append(String.format("%02x", x & 255)); return s.toString(); }
    static byte[] all(InputStream in) throws IOException { ByteArrayOutputStream o = new ByteArrayOutputStream(); byte[] b = new byte[65536]; for (int n; (n = in.read(b)) > 0; ) o.write(b, 0, n); return o.toByteArray(); }
    static String read(File f) throws IOException { if (!f.exists()) return ""; DataInputStream in = new DataInputStream(new FileInputStream(f)); try { byte[] b = new byte[(int) f.length()]; in.readFully(b); return new String(b, "UTF-8"); } finally { in.close(); } }
    static void write(File f, String s) throws IOException { OutputStream o = new FileOutputStream(f); try { o.write(s.getBytes("UTF-8")); } finally { o.close(); } }
    synchronized void save() throws IOException { StringBuilder s = new StringBuilder(); for (Map.Entry<String,String[]> e : devices.entrySet()) s.append(e.getKey() + "\t" + e.getValue()[0] + "\t" + e.getValue()[1] + "\t" + e.getValue()[2] + "\n"); write(new File(data, "devices.txt"), s.toString()); }

    static String ip() { // prefer the hotspot or Wi-Fi card, never mobile data
        String best = "127.0.0.1"; int rank = 0;
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                String name = n.getName();
                int r = name.startsWith("ap") || name.startsWith("swlan") ? 3 : name.startsWith("wlan") ? 2 : name.startsWith("rmnet") || name.startsWith("tun") || name.startsWith("ccmni") ? 0 : 1;
                for (InetAddress a : Collections.list(n.getInetAddresses()))
                    if (a instanceof Inet4Address && a.isSiteLocalAddress() && r > rank) { best = a.getHostAddress(); rank = r; }
            }
        } catch (Exception ignored) {}
        return best;
    }

    public void start() throws IOException {
        socket = new ServerSocket(); socket.setReuseAddress(true); socket.bind(new InetSocketAddress(PORT));
        new Thread() { public void run() {
            while (!socket.isClosed()) try {
                final Socket c = socket.accept();
                final String from = c.getInetAddress().getHostAddress(); final boolean local = c.getInetAddress().isLoopbackAddress();
                if (!local && !enter(from)) { c.close(); continue; }
                new Thread() { public void run() {
                    try { c.setSoTimeout(60000); handle(c); } catch (Exception ignored) {}
                    finally { if (!local) exit(from); try { c.close(); } catch (IOException ignored) {} }
                } }.start();
            } catch (IOException ignored) {}
        } }.start();
    }

    static String line(InputStream in) throws IOException { ByteArrayOutputStream o = new ByteArrayOutputStream(); for (int c; (c = in.read()) >= 0 && c != '\n' && o.size() < 16000; ) if (c != '\r') o.write(c); return o.toString("UTF-8"); }
    static String esc(String s) { StringBuilder o = new StringBuilder("\""); for (char c : s.toCharArray()) { if (c == '"' || c == '\\') o.append('\\').append(c); else if (c < 32) o.append(String.format("\\u%04x", (int) c)); else o.append(c); } return o.append('"').toString(); }
    static void head(OutputStream o, int code, String type, long length, String extra) throws IOException { o.write(("HTTP/1.0 " + code + " X\r\nContent-Type: " + type + "\r\nContent-Length: " + length + "\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'\r\n" + extra + "\r\n").getBytes("UTF-8")); }
    static void reply(OutputStream o, int code, String type, byte[] body, String extra) throws IOException { head(o, code, type, body.length, extra); o.write(body); o.flush(); }
    static void json(OutputStream o, int code, String s) throws IOException { reply(o, code, "application/json", s.getBytes("UTF-8"), ""); }
    static void status(OutputStream o, int code) throws IOException { reply(o, code, "text/plain", new byte[0], ""); }
    static String fields(String[] d) { return "\"name\":" + esc(d[0]) + ",\"code\":" + esc(d[1]) + ",\"status\":" + esc(d[2]); }
    static File free(File folder, String name) { File f = new File(folder, name); int dot = name.lastIndexOf('.'); String stem = dot > 0 ? name.substring(0, dot) : name, ext = dot > 0 ? name.substring(dot) : ""; for (int n = 1; f.exists(); n++) f = new File(folder, stem + " (" + n + ")" + ext); return f; }
    static String safe(String n) { n = n.replaceAll("[\\\\/<>:\"|?*\\x00-\\x1f]", "_").replaceAll("^[ .]+|[ .]+$", ""); if (n.length() > 60) { int dot = n.lastIndexOf('.'); String ext = dot > 0 && n.length() - dot <= 10 ? n.substring(dot) : ""; n = n.substring(0, 60) + ext; } return n; }
    synchronized boolean allowed(String dev) { return devices.containsKey(dev) && devices.get(dev)[2].equals("approved"); }

    void handle(Socket c) throws Exception {
        InputStream in = new BufferedInputStream(c.getInputStream()); OutputStream out = new BufferedOutputStream(c.getOutputStream());
        final Socket conn = c; Timer deadline = new Timer(true); deadline.schedule(new TimerTask() { public void run() { try { conn.close(); } catch (IOException ignored) {} } }, 15000);
        String[] first = line(in).split(" "); if (first.length < 2) return;
        String cookie = "", agent = "", hostName = ""; long length = 0; int count = 0; boolean sized = false;
        for (String h; !(h = line(in)).isEmpty(); ) {
            String l = h.toLowerCase(Locale.ROOT), v = h.substring(h.indexOf(':') + 1).trim();
            if (++count > 60) return; if (l.startsWith("host:")) hostName = v; if (l.startsWith("cookie:")) cookie = v; if (l.startsWith("user-agent:")) agent = v; if (l.startsWith("content-length:")) { length = Long.parseLong(v); sized = true; }
        }
        deadline.cancel();
        if (!hostName.matches("(localhost|\\d+(\\.\\d+){3})(:\\d+)?") || length < 0) { status(out, 403); return; }
        boolean post = first[0].equals("POST"), host = c.getInetAddress().isLoopbackAddress();
        int mark = first[1].indexOf('?'); String path = mark < 0 ? first[1] : first[1].substring(0, mark);
        Map<String,String> q = new HashMap<String,String>();
        if (mark >= 0) for (String pair : first[1].substring(mark + 1).split("&")) { String[] p = pair.split("=", 2); if (p.length == 2) q.put(p[0], URLDecoder.decode(p[1], "UTF-8")); }
        String dev = ""; for (String part : cookie.split(";")) if (part.trim().startsWith("blink_dev=")) dev = part.trim().substring(10);
        if (path.equals("/qrcode.min.js")) { reply(out, 200, "text/javascript", qr, ""); return; }
        if (q.get("k") == null || !java.security.MessageDigest.isEqual(key.getBytes("UTF-8"), q.get("k").getBytes("UTF-8"))) { status(out, 403); return; }
        if (path.equals("/reset") && post && host) {
            synchronized (this) { devices.clear(); save(); notes.get("pc").clear(); notes.get("phone").clear(); key = token(); write(new File(data, "key.txt"), key); }
            seen = 0; reply(out, 200, "text/plain", key.getBytes("UTF-8"), ""); return;
        }
        String to = q.get("to"); String[] me = devices.get(dev);

        if (path.equals("/")) {
            String extra = "";
            if (!host) synchronized (this) {
                int waiting = 0; for (String[] d : devices.values()) if (d[2].equals("pending")) waiting++;
                if (me == null && waiting < 10) {
                    dev = token();
                    String kind = agent.contains("iPhone") ? "iPhone" : agent.contains("iPad") ? "iPad" : agent.contains("Android") ? "Android" : "Device";
                    devices.put(dev, new String[]{kind, dev.substring(0, 4).toUpperCase(Locale.ROOT), "pending"}); save();
                    extra = "Set-Cookie: blink_dev=" + dev + "; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict\r\n";
                }
            }
            String html = new String(page, "UTF-8").replace("PHONE_URL", esc("http://" + ip() + ":" + PORT + "/?k=" + key));
            reply(out, 200, "text/html; charset=utf-8", html.getBytes("UTF-8"), extra); return;
        }
        if (path.equals("/quit") && post && host) { status(out, 200); quit.run(); return; }
        if (path.equals("/leave") && post) { synchronized (this) { if (devices.containsKey(dev) && !devices.get(dev)[2].equals("blocked")) { devices.remove(dev); save(); } } seen = 0; status(out, 200); return; }
        if (path.equals("/decide") && post && host) {
            String a = q.get("action"); String[] d = devices.get(q.get("id"));
            if (d != null && ("approved".equals(a) || "blocked".equals(a))) synchronized (this) { d[2] = a; save(); }
            seen = 0; status(out, 200); return;
        }
        if (path.equals("/devices") && host) {
            StringBuilder s = new StringBuilder("[");
            synchronized (this) { for (Map.Entry<String,String[]> e : devices.entrySet()) s.append(s.length() > 1 ? "," : "").append("{\"id\":" + esc(e.getKey()) + "," + fields(e.getValue()) + "}"); }
            json(out, 200, s + "]"); return;
        }
        if (!"pc".equals(to) && !"phone".equals(to)) { status(out, 403); return; }
        if (!host && !allowed(dev)) {
            if (post) status(out, 403); else json(out, 401, "{" + fields(me != null ? me : new String[]{"", "", "gone"}) + "}");
            return;
        }
        // the other phone may only send to the host, and only read what the host sent it
        if (!host && !to.equals(post ? "pc" : "phone")) { status(out, 403); return; }
        File folder = box(to);

        if (post && path.equals("/note") && length > 0 && length <= 40000) {
            byte[] b = new byte[(int) length]; new DataInputStream(in).readFully(b); String text = new String(b, "UTF-8").trim();
            synchronized (this) { List<String> list = notes.get(to); if (!text.isEmpty()) list.add(0, "{\"id\":" + (++noteId) + ",\"text\":" + esc(text) + "}"); while (list.size() > 30) list.remove(30); }
            status(out, 200);
        } else if (post && path.equals("/clear") && host) {
            synchronized (this) {
                notes.get(to).clear(); File aside = new File(root, "Cleared/" + new SimpleDateFormat("yyyy-MM-dd HHmmss", Locale.ROOT).format(new Date()));
                File[] old = folder.listFiles(); if (old != null) for (File f : old) if (f.isFile() && !f.getName().startsWith(".blink-")) { aside.mkdirs(); f.renameTo(free(aside, f.getName())); }
            }
            status(out, 200);
        } else if (post && path.equals("/send")) {
            String name = safe(q.containsKey("name") ? q.get("name") : ""); if (name.isEmpty()) { status(out, 403); return; }
            if (!sized || length > MAX_FILE || !reserve(folder, length)) { status(out, 413); return; }
            File temp = null;
            try {
                temp = File.createTempFile(".blink-", ".tmp", folder);
                OutputStream f = new FileOutputStream(temp); byte[] b = new byte[1 << 16]; long left = length;
                try { for (int n; left > 0 && (n = in.read(b, 0, (int) Math.min(b.length, left))) > 0; left -= n) f.write(b, 0, n); } finally { f.close(); }
                if (left > 0) return;
                if (!host && !allowed(dev)) { status(out, 403); return; }
                boolean moved; synchronized (this) { moved = temp.renameTo(free(folder, name)); }
                status(out, moved ? 200 : 500);
            } finally { if (temp != null) temp.delete(); synchronized (this) { reserved -= length; } }
        } else if (!post && path.equals("/list")) {
            if (!host) seen = System.currentTimeMillis();
            File[] files = folder.listFiles(); if (files == null) files = new File[0];
            Arrays.sort(files, new Comparator<File>() { public int compare(File a, File b) { return Long.valueOf(b.lastModified()).compareTo(a.lastModified()); } });
            StringBuilder s = new StringBuilder(), n = new StringBuilder();
            for (File f : files) if (f.isFile() && !f.getName().startsWith(".blink-")) s.append(s.length() > 0 ? "," : "").append("{\"name\":" + esc(f.getName()) + ",\"size\":" + f.length() + "}");
            synchronized (this) { for (String x : notes.get(to)) n.append(n.length() > 0 ? "," : "").append(x); }
            reply(out, 200, "application/json", ("{\"files\":[" + s + "],\"notes\":[" + n + "]}").getBytes("UTF-8"), "X-Phone: " + (System.currentTimeMillis() - seen < 8000 ? "1" : "0") + "\r\n");
        } else if (!post && path.equals("/get")) {
            File f = new File(folder, new File(q.containsKey("name") ? q.get("name") : "").getName()); if (!f.isFile() || f.getName().startsWith(".")) { status(out, 404); return; }
            head(out, 200, "application/octet-stream", f.length(), "Content-Disposition: attachment; filename*=UTF-8''" + URLEncoder.encode(f.getName(), "UTF-8").replace("+", "%20") + "\r\n");
            InputStream s = new FileInputStream(f); try { byte[] b = new byte[1 << 16]; for (int n; (n = s.read(b)) > 0; ) out.write(b, 0, n); } finally { s.close(); } out.flush();
        } else status(out, 404);
    }
}
