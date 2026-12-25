package app.offloop;

import android.annotation.SuppressLint;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.MutableContextWrapper;
import android.content.pm.ApplicationInfo;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

/**
 * Страница Offloop, которая играет музыку. Одна на всё приложение и живёт отдельно от окна:
 * из машины и с виджета музыка включается, даже если окно не открывали. Всё здесь только на главном потоке.
 */
final class Player {
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    static WebView web;
    static MainActivity activity;
    static String look, problem;
    private static MutableContextWrapper context;
    private static String address, waiting;
    private static boolean ready, starting;

    private Player() {}

    /** Музыка должна играть и при погашенном экране, поэтому страница не узнаёт, что её не видно. */
    private static class PlayerView extends WebView {
        PlayerView(Context context) { super(context); }

        @Override protected void onWindowVisibilityChanged(int visibility) { super.onWindowVisibilityChanged(View.VISIBLE); }
    }

    static void attach(MainActivity window) {
        activity = window;
        start(window);
        context.setBaseContext(window);
        leaveWindow();
        window.box.addView(web, 0);
        if (look != null) window.look(look);
        if (problem != null) window.fail(problem);
    }

    static void detach(MainActivity window) {
        if (activity != window) return; // уже открыто новое окно
        activity = null;
        if (web != null) {
            leaveWindow();
            context.setBaseContext(window.getApplicationContext());
        }
        freeIfUnused();
    }

    private static void leaveWindow() {
        if (web.getParent() != null) ((ViewGroup) web.getParent()).removeView(web);
    }

    /** Окна нет и музыки нет: страница больше не нужна. */
    static void freeIfUnused() {
        if (activity == null && MusicService.live == null) quit();
    }

    static void quit() {
        waiting = null;
        ready = false;
        if (web == null) return;
        leaveWindow();
        web.destroy();
        web = null;
    }

    static void start(Context from) {
        if (web == null) create(from.getApplicationContext());
        if (address != null || starting) return;
        starting = true;
        problem = null;
        Context app = from.getApplicationContext();
        new Thread(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(app));
                String at = Python.getInstance().getModule("offloop.server").callAttr("start_on_phone", app.getFilesDir().getPath()).toString();
                MAIN.post(() -> {
                    address = at;
                    if (web != null) web.loadUrl(at);
                });
            } catch (RuntimeException e) {
                Log.e("Offloop", "Python не запустился", e);
                MAIN.post(() -> {
                    problem = String.valueOf(e.getMessage());
                    if (activity != null) activity.fail(problem);
                });
            } finally {
                MAIN.post(() -> starting = false);
            }
        }).start();
    }

    /** Выполнить на открытой странице. */
    static void run(String script) {
        MAIN.post(() -> { if (web != null) web.evaluateJavascript(script, null); });
    }

    /** Команда со шторки, гарнитуры, виджета или из машины. Страница ещё не открыта: выполнится, когда откроется. */
    static void ask(Context from, String script) {
        Log.i("Offloop", "Команда: " + script);
        start(from);
        if (ready) run(script); else waiting = script;
    }

    static boolean opening() { return waiting != null; }

    @SuppressLint("SetJavaScriptEnabled")
    private static void create(Context app) {
        ready = false;
        context = new MutableContextWrapper(app);
        web = new PlayerView(context);
        web.setBackgroundColor(app.getColor(R.color.night));
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        WebView.setWebContentsDebuggingEnabled((app.getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        web.addJavascriptInterface(new Bridge(app), "OffloopPhone");
        web.setWebViewClient(new WebViewClient() {
            // телефону не хватило памяти, и он закрыл страницу: открываем её снова, а не падаем вместе с ней
            @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                Log.w("Offloop", "Страница закрыта системой, открываю заново");
                if (view != web) return true;
                quit();
                if (MusicService.live != null) MusicService.live.silence();
                if (activity != null) attach(activity); else freeIfUnused();
                return true;
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (address != null && url.startsWith(address)) return false;
                // чужие страницы открываем в обычном браузере
                if ("https".equals(request.getUrl().getScheme()) && activity != null) activity.open(new Intent(Intent.ACTION_VIEW, request.getUrl()));
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            // камера нужна странице, чтобы прочитать QR-код с ПК
            @Override public void onPermissionRequest(PermissionRequest request) {
                boolean ours = address != null && Uri.parse(address).getAuthority().equals(request.getOrigin().getAuthority());
                if (ours && activity != null) activity.askCamera(request); else request.deny();
            }

            @Override public void onPermissionRequestCanceled(PermissionRequest request) { if (activity != null) activity.camera = null; }

            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                return activity != null && activity.choose(callback);
            }
        });
        if (address != null) web.loadUrl(address);
    }

    /** То, что страница может попросить у телефона (offloop/web/app.js, tellPhone). Вызывается не на главном потоке. */
    private static final class Bridge {
        private interface Work { void on(MainActivity window); }

        private final Context app;

        Bridge(Context app) { this.app = app; }

        private void window(Work work) { MAIN.post(() -> { if (activity != null) work.on(activity); }); }

        @JavascriptInterface public void state(String json) { MAIN.post(() -> { if (web != null) MusicService.show(app, json); }); }

        @JavascriptInterface public void menu(String json) { MAIN.post(() -> MusicService.saveMenu(app, json)); }

        @JavascriptInterface public void ready() {
            MAIN.post(() -> {
                ready = true;
                if (waiting != null) run(waiting);
                waiting = null;
            });
        }

        @JavascriptInterface public void look(String color) {
            MAIN.post(() -> {
                look = color;
                if (activity != null) activity.look(color);
            });
        }

        @JavascriptInterface public void install(String path) { window(w -> w.installUpdate(path)); }

        @JavascriptInterface public void share(String text) {
            window(w -> {
                Intent send = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text);
                try { w.startActivity(Intent.createChooser(send, null)); } catch (ActivityNotFoundException e) { Log.w("Offloop", "Нечем поделиться", e); }
            });
        }

        @JavascriptInterface public void save(String name, String text) { window(w -> w.save(name, text)); }
    }
}
