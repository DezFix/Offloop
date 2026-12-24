package app.offloop;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;

/** Окно Offloop: запускает Python внутри телефона и показывает его страницу. */
public class MainActivity extends Activity {
    private static final int SAVE = 1, OPEN = 2, CAMERA = 3;
    private static final String INSTALLED = "app.offloop.INSTALLED";
    static MainActivity current;

    /** Ответ системы на установку обновления. */
    private final BroadcastReceiver installed = new BroadcastReceiver() {
        @SuppressWarnings("deprecation")
        @Override public void onReceive(Context context, Intent intent) {
            int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent ask = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                if (ask != null) open(ask);
            } else if (status == PackageInstaller.STATUS_FAILURE_CONFLICT || status == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE) {
                run("toast(L('Эта версия не ставится поверх старой. Скачай её с GitHub'))");
            } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
                Log.w("Offloop", "Обновление не поставилось: " + intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
                run("toast(L('Обновление не поставилось'))");
            }
        }
    };

    private FrameLayout box;
    private WebView web;
    private String address, textToSave;
    private ValueCallback<Uri[]> chooser;
    private PermissionRequest camera;

    /** Музыка должна играть и при погашенном экране, поэтому страница не узнаёт, что её не видно. */
    private static class PlayerView extends WebView {
        PlayerView(Context context) { super(context); }

        @Override protected void onWindowVisibilityChanged(int visibility) { super.onWindowVisibilityChanged(View.VISIBLE); }
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        current = this;
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(installed, new IntentFilter(INSTALLED), Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(installed, new IntentFilter(INSTALLED));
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
            // телефону не хватило памяти, и он закрыл страницу: открываем её снова, а не падаем вместе с ней
            @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                Log.w("Offloop", "Страница закрыта системой, открываю заново");
                recreate();
                return true;
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (address != null && url.startsWith(address)) return false;
                // чужие страницы открываем в обычном браузере
                if ("https".equals(request.getUrl().getScheme())) open(new Intent(Intent.ACTION_VIEW, request.getUrl()));
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            // камера нужна странице, чтобы прочитать QR-код с ПК
            @Override public void onPermissionRequest(PermissionRequest request) {
                boolean ours = address != null && Uri.parse(address).getAuthority().equals(request.getOrigin().getAuthority());
                if (!ours || !Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) {
                    request.deny();
                    return;
                }
                camera = request;
                if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) answerCamera(true);
                else requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA);
            }

            @Override public void onPermissionRequestCanceled(PermissionRequest request) { camera = null; }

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

    /** Передать скачанный файл системе. Проверяет и ставит его она сама. */
    private void install(File file) throws IOException {
        PackageInstaller installer = getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(getPackageName());
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        try (PackageInstaller.Session session = installer.openSession(installer.createSession(params))) {
            try (OutputStream out = session.openWrite("offloop.apk", 0, file.length())) {
                Files.copy(file.toPath(), out);
                session.fsync(out);
            }
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
            Intent answer = new Intent(INSTALLED).setPackage(getPackageName());
            session.commit(PendingIntent.getBroadcast(this, 0, answer, flags).getIntentSender());
        }
    }

    private void answerCamera(boolean yes) {
        if (camera == null) return;
        if (yes) camera.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE}); else camera.deny();
        camera = null;
    }

    @Override public void onRequestPermissionsResult(int request, String[] names, int[] results) {
        super.onRequestPermissionsResult(request, names, results);
        if (request == CAMERA) answerCamera(results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED);
    }

    private void open(Intent intent) {
        try { startActivity(intent); } catch (ActivityNotFoundException e) { Log.w("Offloop", "Нет браузера", e); }
    }

    // страница всегда считает себя видимой, поэтому о возвращении в приложение говорим ей сами
    @Override protected void onStart() {
        super.onStart();
        run("typeof catchUp === 'function' && catchUp()");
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
        unregisterReceiver(installed);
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

        @JavascriptInterface public void install(String path) {
            new Thread(() -> {
                try {
                    File file = new File(path).getCanonicalFile(), folder = new File(getFilesDir(), "updates").getCanonicalFile();
                    if (!folder.equals(file.getParentFile())) throw new IOException("чужая папка");
                    MainActivity.this.install(file);
                } catch (IOException | RuntimeException e) {
                    Log.e("Offloop", "Обновление не поставилось", e);
                    MainActivity.this.run("toast(L('Обновление не поставилось'))");
                }
            }).start();
        }

        @JavascriptInterface public void share(String text) {
            Intent send = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text);
            runOnUiThread(() -> startActivity(Intent.createChooser(send, null)));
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
