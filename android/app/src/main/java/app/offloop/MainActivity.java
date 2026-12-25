package app.offloop;

import android.Manifest;
import android.app.Activity;
import android.app.PendingIntent;
import android.app.SearchManager;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.util.Log;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.widget.FrameLayout;
import android.widget.TextView;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;

/** Окно Offloop. Саму страницу держит Player: она играет и без окна. */
public class MainActivity extends Activity {
    private static final int SAVE = 1, OPEN = 2, CAMERA = 3;
    private static final String INSTALLED = "app.offloop.INSTALLED";

    /** Ответ системы на установку обновления. */
    private final BroadcastReceiver installed = new BroadcastReceiver() {
        @SuppressWarnings("deprecation")
        @Override public void onReceive(Context context, Intent intent) {
            int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent ask = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                if (ask != null) open(ask);
            } else if (status == PackageInstaller.STATUS_FAILURE_CONFLICT || status == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE) {
                Player.run("toast(L('Эта версия не ставится поверх старой. Скачай её с GitHub'))");
            } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
                Log.w("Offloop", "Обновление не поставилось: " + intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
                Player.run("toast(L('Обновление не поставилось'))");
            }
        }
    };

    FrameLayout box;
    PermissionRequest camera;
    private String textToSave;
    private ValueCallback<Uri[]> chooser;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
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

        Player.attach(this);
        askedToPlay(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        askedToPlay(intent);
    }

    /** «Окей, включи … в Offloop» */
    private void askedToPlay(Intent intent) {
        if (intent == null || !MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH.equals(intent.getAction())) return;
        Player.ask(this, MusicService.find(intent.getStringExtra(SearchManager.QUERY)));
        intent.setAction(Intent.ACTION_MAIN); // окно могут создать заново, а просили один раз
    }

    void fail(String why) {
        TextView text = new TextView(this);
        text.setPadding(60, 120, 60, 60);
        text.setText(getString(R.string.failed) + "\n\n" + why);
        box.addView(text);
    }

    @SuppressWarnings("deprecation")
    void look(String color) {
        int c = Color.parseColor(color);
        box.setBackgroundColor(c);
        boolean light = Color.luminance(c) > 0.5;
        getWindow().getDecorView().setSystemUiVisibility(light ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0);
    }

    @SuppressWarnings("deprecation")
    boolean choose(ValueCallback<Uri[]> callback) {
        if (chooser != null) chooser.onReceiveValue(null);
        chooser = callback;
        try {
            startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), OPEN);
            return true;
        } catch (ActivityNotFoundException e) {
            chooser = null;
            return false;
        }
    }

    @SuppressWarnings("deprecation")
    void save(String name, String text) {
        textToSave = text;
        Intent create = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/json").putExtra(Intent.EXTRA_TITLE, name);
        try { startActivityForResult(create, SAVE); } catch (ActivityNotFoundException e) { Player.run("toast(L('На телефоне нет приложения для файлов'))"); }
    }

    void installUpdate(String path) {
        new Thread(() -> {
            try {
                File file = new File(path).getCanonicalFile(), folder = new File(getFilesDir(), "updates").getCanonicalFile();
                if (!folder.equals(file.getParentFile())) throw new IOException("чужая папка");
                install(file);
            } catch (IOException | RuntimeException e) {
                Log.e("Offloop", "Обновление не поставилось", e);
                Player.run("toast(L('Обновление не поставилось'))");
            }
        }).start();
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

    void askCamera(PermissionRequest request) {
        if (!Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) {
            request.deny();
            return;
        }
        camera = request;
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) answerCamera(true);
        else requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA);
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

    void open(Intent intent) {
        try { startActivity(intent); } catch (ActivityNotFoundException e) { Log.w("Offloop", "Нет браузера", e); }
    }

    // страница всегда считает себя видимой, поэтому о возвращении в приложение говорим ей сами
    @Override protected void onStart() {
        super.onStart();
        Player.run("typeof catchUp === 'function' && catchUp()");
    }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() {
        if (Player.web == null) { moveTaskToBack(true); return; }
        Player.web.evaluateJavascript("typeof goBack === 'function' && goBack()", done -> { if (!"true".equals(done)) moveTaskToBack(true); });
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        if (request == OPEN && chooser != null) {
            chooser.onReceiveValue(uri == null ? null : new Uri[]{uri});
            chooser = null;
        } else if (request == SAVE && uri != null && textToSave != null) {
            try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                out.write(textToSave.getBytes(StandardCharsets.UTF_8));
                Player.run("toast(L('Файл сохранён'))");
            } catch (Exception e) {
                Log.e("Offloop", "Файл не сохранён", e);
                Player.run("toast(L('Не получилось сохранить файл'))");
            }
        } else super.onActivityResult(request, result, data);
    }

    @Override protected void onDestroy() {
        unregisterReceiver(installed);
        if (chooser != null) chooser.onReceiveValue(null);
        Player.detach(this);
        super.onDestroy();
    }
}
