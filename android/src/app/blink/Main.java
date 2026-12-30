package app.blink;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.*;
import android.view.WindowManager;
import android.webkit.*;
import android.widget.Toast;
import java.io.*;

public class Main extends Activity {
    static Server server;
    WebView web; ValueCallback<Uri[]> picking;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        web = new WebView(this); setContentView(web);
        web.getSettings().setJavaScriptEnabled(true); web.getSettings().setAllowFileAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, String url) {
                if (url.startsWith("http://127.0.0.1:")) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); } catch (Exception ignored) {}
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> done, FileChooserParams p) {
                if (picking != null) picking.onReceiveValue(null);
                picking = done;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                startActivityForResult(i, 1); return true;
            }
        });
        web.setDownloadListener(new DownloadListener() {
            public void onDownloadStart(String url, String agent, String disposition, String type, long length) {
                Toast.makeText(Main.this, "Already saved in Download/Blink", Toast.LENGTH_LONG).show();
            }
        });
        if (checkSelfPermission("android.permission.WRITE_EXTERNAL_STORAGE") == PackageManager.PERMISSION_GRANTED) begin();
        else requestPermissions(new String[]{"android.permission.WRITE_EXTERNAL_STORAGE"}, 2);
    }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) begin();
        else web.loadData("<h2>Blink needs access to files to save what you receive. Allow it in Settings, then reopen Blink.</h2>", "text/html; charset=utf-8", null);
    }

    byte[] asset(String name) throws IOException { InputStream in = getAssets().open(name); try { return Server.all(in); } finally { in.close(); } }

    void begin() {
        try {
            if (server == null) {
                Server s = new Server(new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "Blink"),
                    getFilesDir(), asset("page.html"), asset("qrcode.min.js"), new Runnable() {
                        public void run() { new Handler(Looper.getMainLooper()).postDelayed(new Runnable() { public void run() { finishAffinity(); System.exit(0); } }, 500); }
                    });
                s.start(); server = s;
            }
            web.loadUrl("http://127.0.0.1:" + Server.PORT + "/?k=" + server.key);
        } catch (IOException e) {
            web.loadData("<h2>Blink could not start. Restart your phone and try again.</h2>", "text/html; charset=utf-8", null);
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (request != 1 || picking == null) return;
        Uri[] uris = null;
        if (result == RESULT_OK && data != null) {
            if (data.getClipData() != null) { uris = new Uri[data.getClipData().getItemCount()]; for (int i = 0; i < uris.length; i++) uris[i] = data.getClipData().getItemAt(i).getUri(); }
            else if (data.getData() != null) uris = new Uri[]{data.getData()};
        }
        picking.onReceiveValue(uris); picking = null;
    }

    @Override public void onBackPressed() { moveTaskToBack(true); }
}
