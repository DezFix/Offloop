package app.offloop;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/** Окно Offloop: запускает Python внутри телефона и показывает его страницу. */
public class MainActivity extends Activity {
    private static final int SAVE = 1, OPEN = 2;
    static MainActivity current;

    private FrameLayout box;
    private WebView web;
    private String address, textToSave;
    private ValueCallback<Uri[]> chooser;

    /** Музыка должна играть и при погашенном экране, поэтому страница не узнаёт, что её не видно. */
    private static class PlayerView extends WebView {
        PlayerView(Context context) { super(context); }

        @Override protected void onWindowVisibilityChanged(int visibility) { super.onWindowVisibilityChanged(View.VISIBLE); }
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        current = this;
        box = new FrameLayout(this);
        box.setBackgroundColor(getColor(R.color.night));
        box.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(), insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
        setContentView(box);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);

        web = new PlayerView(this);
        web.setBackgroundColor(getColor(R.color.night));
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        web.addJavascriptInterface(new Bridge(), "OffloopPhone");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (address != null && url.startsWith(address)) return false;
                // чужие страницы открываем в обычном браузере
                if ("https".equals(request.getUrl().getScheme())) open(new Intent(Intent.ACTION_VIEW, request.getUrl()));
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (chooser != null) chooser.onReceiveValue(null);
                chooser = callback;
                Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                try {
                    startActivityForResult(pick, OPEN);
                    return true;
                } catch (ActivityNotFoundException e) {
                    chooser = null;
                    return false;
                }
            }
        });
        box.addView(web);
        new Thread(this::startPython).start();
    }

    private void startPython() {
        try {
            synchronized (MainActivity.class) {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
            }
            address = Python.getInstance().getModule("offloop.server").callAttr("start_on_phone", getFilesDir().getPath()).toString();
            runOnUiThread(() -> { if (web != null) web.loadUrl(address); });
        } catch (RuntimeException e) {
            Log.e("Offloop", "Python не запустился", e);
            runOnUiThread(() -> {
                TextView text = new TextView(this);
                text.setPadding(60, 120, 60, 60);
                text.setText(getString(R.string.failed) + "\n\n" + e.getMessage());
                box.addView(text);
            });
        }
    }

    private void open(Intent intent) {
        try { startActivity(intent); } catch (ActivityNotFoundException e) { Log.w("Offloop", "Нет браузера", e); }
    }

    /** Нажатия из шторки, с экрана блокировки и гарнитуры. */
    void run(String script) {
        runOnUiThread(() -> { if (web != null) web.evaluateJavascript(script, null); });
    }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() {
        web.evaluateJavascript("typeof goBack === 'function' && goBack()", done -> { if (!"true".equals(done)) moveTaskToBack(true); });
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        if (request == OPEN && chooser != null) {
            chooser.onReceiveValue(uri == null ? null : new Uri[]{uri});
            chooser = null;
        } else if (request == SAVE && uri != null && textToSave != null) {
            try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                out.write(textToSave.getBytes(StandardCharsets.UTF_8));
                run("toast(L('Настройки сохранены'))");
            } catch (Exception e) {
                Log.e("Offloop", "Файл не сохранён", e);
                run("toast(L('Не получилось сохранить файл'))");
            }
        } else super.onActivityResult(request, result, data);
    }

    @Override protected void onDestroy() {
        if (current == this) {
            current = null;
            stopService(new Intent(this, MusicService.class));
        }
        box.removeView(web);
        web.destroy();
        web = null;
        super.onDestroy();
    }

    /** То, что страница может попросить у телефона (offloop/web/app.js, tellPhone). */
    private class Bridge {
        @JavascriptInterface public void state(String json) { runOnUiThread(() -> MusicService.show(MainActivity.this, json)); }

        @JavascriptInterface public void look(String color) {
            runOnUiThread(() -> {
                int c = Color.parseColor(color);
                box.setBackgroundColor(c);
                boolean light = Color.luminance(c) > 0.5;
                int flags = light ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0;
                getWindow().getDecorView().setSystemUiVisibility(flags);
            });
        }

        @JavascriptInterface public void save(String name, String text) {
            runOnUiThread(() -> {
                textToSave = text;
                Intent create = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("application/json").putExtra(Intent.EXTRA_TITLE, name);
                try { startActivityForResult(create, SAVE); } catch (ActivityNotFoundException e) { run("toast(L('На телефоне нет приложения для файлов'))"); }
            });
        }
    }
}
