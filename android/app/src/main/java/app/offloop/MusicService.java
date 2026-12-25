package app.offloop;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.Icon;
import android.media.AudioManager;
import android.media.MediaDescription;
import android.media.MediaMetadata;
import android.media.browse.MediaBrowser;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.Process;
import android.service.media.MediaBrowserService;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Не даёт Android остановить музыку в фоне и показывает её в шторке, на экране блокировки, на виджете и в машине.
 * Служба открыта для Android Auto, то есть и для чужих приложений: снаружи принимаем только три кнопки и номера из своего списка.
 */
public class MusicService extends MediaBrowserService {
    private static final String CHANNEL = "music";
    private static final int NOTE = 1;
    private static final long IDLE = 3 * 60 * 60 * 1000; // после такой паузы служба выключается

    private static final String PLAY = "playing || act('toggle')", PAUSE = "playing && act('toggle')";
    static final String TOGGLE = "toggle", NEXT = "next", PREV = "prev"; // кнопки шторки и виджета
    private static final List<String> BUTTONS = Arrays.asList(TOGGLE, NEXT, PREV);
    private static final String ROOT = "root";
    /** Кому виден список музыки: машина, часы, ассистент и сама система. */
    private static final List<String> FRIENDS = Arrays.asList("com.google.android.projection.gearhead", "com.google.android.googlequicksearchbox",
            "com.google.android.carassistant", "com.google.android.wearable.app", "com.google.android.gms", "com.android.systemui", "com.android.bluetooth");

    static MusicService live;
    static Bitmap cover;
    private static JSONObject told; // что страница сообщила последним

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable idle = this::finish;
    private MediaSession session;
    private PowerManager.WakeLock awake;
    private String title = "", artist = "", art = "";
    private long length;
    boolean playing;

    private final BroadcastReceiver unplugged = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { script(PAUSE); } // вынули наушники
    };

    static void show(Context context, String json) {
        Intent intent = new Intent(context, MusicService.class);
        try {
            told = new JSONObject(json);
            if (told.getBoolean("playing")) context.startForegroundService(intent);
            else context.startService(intent);
        } catch (JSONException | IllegalStateException e) {
            Log.w("Offloop", "Служба не запущена", e);
            if (live != null) live.showTold();
        }
    }

    static SharedPreferences saved(Context context) { return context.getSharedPreferences("music", Context.MODE_PRIVATE); }

    static void saveMenu(Context context, String json) {
        saved(context).edit().putString("menu", json).apply();
        if (live == null) return;
        live.notifyChildrenChanged(ROOT);
        for (String[] item : live.menu()) live.notifyChildrenChanged("tab:" + item[3]);
    }

    static String find(String text) { return "phoneFind(" + JSONObject.quote(text == null ? "" : text) + ")"; }

    static PendingIntent press(Context context, String button) {
        return PendingIntent.getForegroundService(context, 0, new Intent(context, MusicService.class).setAction(button), PendingIntent.FLAG_IMMUTABLE);
    }

    private void script(String code) { Player.ask(this, code); }

    /** Включить: странице, может быть, ещё нужно открыться, поэтому сразу показываем, что готовимся. */
    private void begin(String code) {
        if (!playing) state(PlaybackState.STATE_BUFFERING, 0);
        script(code);
        try { startForegroundService(new Intent(this, MusicService.class)); } // машина только подключена к службе, а музыке нужна запущенная
        catch (IllegalStateException e) { Log.w("Offloop", "Служба не запущена", e); }
    }

    @Override public void onCreate() {
        super.onCreate();
        live = this;
        getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CHANNEL, getString(R.string.music), NotificationManager.IMPORTANCE_LOW));
        awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "offloop:music");
        awake.setReferenceCounted(false);
        session = new MediaSession(this, "Offloop");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { begin(PLAY); }
            @Override public void onPause() { script(PAUSE); }
            @Override public void onStop() { script(PAUSE); }
            @Override public void onSkipToNext() { script("act('next')"); }
            @Override public void onSkipToPrevious() { script("act('prev')"); }
            @Override public void onSeekTo(long pos) { script("seek(" + pos / 1000.0 + ")"); }
            @Override public void onPlayFromSearch(String text, Bundle more) { begin(find(text)); }
            @Override public void onPlayFromMediaId(String id, Bundle more) {
                for (String[] item : menu()) if (item[0].equals(id)) begin("phoneDo(" + JSONObject.quote(id) + ")");
            }
        });
        title = saved(this).getString("title", "Offloop");
        artist = saved(this).getString("artist", "");
        state(PlaybackState.STATE_PAUSED, 0);
        session.setActive(true);
        setSessionToken(session.getSessionToken());
        IntentFilter filter = new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(unplugged, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(unplugged, filter);
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        String action = intent == null ? null : intent.getAction();
        if (BUTTONS.contains(action)) script("act('" + action + "')");
        showTold();
        return START_NOT_STICKY;
    }

    private void showTold() {
        JSONObject state = told;
        told = null;
        try {
            if (state != null) update(state);
            else {
                describe(); // система ждёт уведомление сразу, даже если страница ещё открывается
                rest();
            }
        } catch (JSONException e) {
            Log.w("Offloop", "Непонятное состояние", e);
        } catch (IllegalStateException e) {
            Log.w("Offloop", "Android не дал показать шторку", e);
        }
    }

    private void update(JSONObject s) throws JSONException {
        title = s.getString("title");
        artist = s.getString("artist");
        playing = s.getBoolean("playing");
        length = s.getLong("len");
        String picture = s.isNull("art") ? "" : s.optString("art");
        if (!picture.equals(art)) {
            art = picture;
            cover = null;
            if (art.startsWith("https://")) {
                String[] hosts = s.optString("mirrors").trim().split("\\s+");
                new Thread(() -> loadCover(picture, hosts)).start();
            }
        }
        state(playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED, s.getLong("pos"));
        saved(this).edit().putString("title", title).putString("artist", artist).apply();
        describe();
        rest();
    }

    private void state(int now, long at) {
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(PlaybackState.ACTION_PLAY_FROM_MEDIA_ID | PlaybackState.ACTION_PLAY_FROM_SEARCH | PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_STOP
                        | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_SEEK_TO)
                .setState(now, at, now == PlaybackState.STATE_PLAYING ? 1 : 0)
                .build());
    }

    /** Без музыки телефону можно спать, а службе потом закрыться. */
    private void rest() {
        main.removeCallbacks(idle);
        if (playing) awake.acquire(length + 10 * 60 * 1000);
        else {
            main.postDelayed(idle, IDLE);
            if (Player.opening()) awake.acquire(2 * 60 * 1000); // команда ждёт страницу
            else if (awake.isHeld()) awake.release();
        }
    }

    private void describe() {
        MediaMetadata.Builder data = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, artist)
                .putLong(MediaMetadata.METADATA_KEY_DURATION, length);
        if (cover != null) data.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, cover);
        session.setMetadata(data.build());
        Widget.draw(this);

        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification note = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.note).setLargeIcon(cover).setContentTitle(title).setContentText(artist)
                .setContentIntent(open).setVisibility(Notification.VISIBILITY_PUBLIC).setOngoing(playing).setShowWhen(false)
                .addAction(button(R.drawable.prev, getString(R.string.previous), PREV))
                .addAction(playing ? button(R.drawable.pause, getString(R.string.pause), TOGGLE) : button(R.drawable.play, getString(R.string.play), TOGGLE))
                .addAction(button(R.drawable.next, getString(R.string.next), NEXT))
                .setStyle(new Notification.MediaStyle().setMediaSession(session.getSessionToken()).setShowActionsInCompactView(0, 1, 2))
                .build();
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        else startForeground(NOTE, note);
    }

    private Notification.Action button(int icon, String text, String code) {
        return new Notification.Action.Builder(Icon.createWithResource(this, icon), text, press(this, code)).build();
    }

    /** Серверы обложек часто не отвечают, поэтому по очереди пробуем и запасные. */
    private void loadCover(String from, String[] hosts) {
        for (int i = -1; i < hosts.length; i++) {
            try {
                URL url = new URL(from);
                if (i >= 0) {
                    if (!hosts[i].startsWith("https://")) continue;
                    url = new URL(new URL(hosts[i]), url.getFile());
                }
                HttpURLConnection http = (HttpURLConnection) url.openConnection();
                http.setConnectTimeout(4000);
                http.setReadTimeout(4000);
                try (InputStream in = http.getInputStream()) {
                    Bitmap picture = BitmapFactory.decodeStream(in);
                    if (picture == null) continue;
                    main.post(() -> {
                        if (session != null && from.equals(art)) {
                            cover = picture;
                            describe();
                        }
                    });
                    return;
                }
            } catch (Exception e) {
                // этот сервер не ответил, пробуем следующий
            }
        }
        Log.i("Offloop", "Обложка для шторки не загрузилась");
    }

    // ---------- список для машины
    /** Пункты от страницы: номер, название, пояснение, вкладка. Пока Offloop не открывали, есть только «Удиви меня». */
    private List<String[]> menu() {
        List<String[]> found = new ArrayList<>();
        try {
            JSONArray all = new JSONArray(saved(this).getString("menu", "[]"));
            for (int i = 0; i < all.length(); i++) {
                JSONArray one = all.getJSONArray(i);
                found.add(new String[]{one.getString(0), one.getString(1), one.getString(2), one.getString(3)});
            }
        } catch (JSONException e) {
            Log.w("Offloop", "Непонятный список", e);
        }
        if (found.isEmpty()) found.add(new String[]{"wow:", getString(R.string.surprise), "", "Offloop"});
        return found;
    }

    @Override public BrowserRoot onGetRoot(String client, int uid, Bundle hints) {
        boolean friend = uid == Process.myUid() || uid == Process.SYSTEM_UID || FRIENDS.contains(client);
        return friend ? new BrowserRoot(ROOT, null) : null;
    }

    @Override public void onLoadChildren(String parent, Result<List<MediaBrowser.MediaItem>> result) {
        List<MediaBrowser.MediaItem> items = new ArrayList<>();
        if (ROOT.equals(parent)) {
            Set<String> tabs = new LinkedHashSet<>();
            for (String[] item : menu()) tabs.add(item[3]);
            for (String tab : tabs) items.add(item("tab:" + tab, tab, "", MediaBrowser.MediaItem.FLAG_BROWSABLE));
        } else {
            for (String[] item : menu()) if (parent.equals("tab:" + item[3])) items.add(item(item[0], item[1], item[2], MediaBrowser.MediaItem.FLAG_PLAYABLE));
        }
        result.sendResult(items);
    }

    private static MediaBrowser.MediaItem item(String id, String name, String about, int kind) {
        return new MediaBrowser.MediaItem(new MediaDescription.Builder().setMediaId(id).setTitle(name).setSubtitle(about).build(), kind);
    }

    /** Приложение смахнули: музыка кончилась. Машина может остаться подключённой, тогда служба ждёт следующей команды. */
    @Override public void onTaskRemoved(Intent root) {
        Player.quit();
        silence();
        finish();
    }

    /** Страница закрылась вместе с музыкой. */
    void silence() {
        told = null;
        playing = false;
        state(PlaybackState.STATE_PAUSED, 0);
        if (awake.isHeld()) awake.release();
        Widget.draw(this);
    }

    @SuppressWarnings("deprecation")
    private void finish() {
        stopForeground(true);
        stopSelf();
    }

    @Override public void onDestroy() {
        live = null;
        Widget.draw(this);
        main.removeCallbacksAndMessages(null);
        unregisterReceiver(unplugged);
        if (awake.isHeld()) awake.release();
        session.release();
        session = null;
        Player.freeIfUnused();
        super.onDestroy();
    }
}
