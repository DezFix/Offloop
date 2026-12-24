package app.offloop;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.Icon;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.util.Log;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/** Не даёт Android остановить музыку в фоне и показывает её в шторке и на экране блокировки. */
public class MusicService extends Service {
    private static final String CHANNEL = "music";
    private static final int NOTE = 1;
    private static final long IDLE = 3 * 60 * 60 * 1000; // после такой паузы служба выключается

    private static final String TOGGLE = "act('toggle')", PLAY = "playing || act('toggle')", PAUSE = "playing && act('toggle')";
    private static final String NEXT = "act('next')", PREV = "act('prev')";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable idle = this::stopSelf;
    private MediaSession session;
    private PowerManager.WakeLock awake;
    private String title = "", artist = "", art = "";
    private long length;
    private Bitmap cover;
    private boolean playing;

    private final BroadcastReceiver unplugged = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { script(PAUSE); } // вынули наушники
    };

    static void show(Context context, String json) {
        Intent intent = new Intent(context, MusicService.class).putExtra("state", json);
        try {
            if (new JSONObject(json).getBoolean("playing")) context.startForegroundService(intent);
            else context.startService(intent);
        } catch (JSONException | IllegalStateException e) {
            Log.w("Offloop", "Шторка не обновлена", e);
        }
    }

    private static void script(String code) {
        Log.i("Offloop", "Команда: " + code);
        if (MainActivity.current != null) MainActivity.current.run(code);
    }

    @Override public void onCreate() {
        getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel(CHANNEL, getString(R.string.music), NotificationManager.IMPORTANCE_LOW));
        awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "offloop:music");
        awake.setReferenceCounted(false);
        session = new MediaSession(this, "Offloop");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { script(PLAY); }
            @Override public void onPause() { script(PAUSE); }
            @Override public void onStop() { script(PAUSE); }
            @Override public void onSkipToNext() { script(NEXT); }
            @Override public void onSkipToPrevious() { script(PREV); }
            @Override public void onSeekTo(long pos) { script("seek(" + pos / 1000.0 + ")"); }
        });
        session.setActive(true);
        IntentFilter filter = new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(unplugged, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(unplugged, filter);
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        String action = intent == null ? null : intent.getAction();
        if (action != null) script(action);
        String json = intent == null ? null : intent.getStringExtra("state");
        if (json != null) {
            try { update(new JSONObject(json)); } catch (JSONException e) { Log.w("Offloop", "Непонятное состояние", e); }
        }
        return START_NOT_STICKY;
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
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_STOP
                        | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_SEEK_TO)
                .setState(playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED, s.getLong("pos"), playing ? 1 : 0)
                .build());
        describe();
        main.removeCallbacks(idle);
        if (playing) awake.acquire(length + 10 * 60 * 1000);
        else {
            main.postDelayed(idle, IDLE);
            if (awake.isHeld()) awake.release();
        }
    }

    private void describe() {
        MediaMetadata.Builder data = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, artist)
                .putLong(MediaMetadata.METADATA_KEY_DURATION, length);
        if (cover != null) data.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, cover);
        session.setMetadata(data.build());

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
        PendingIntent press = PendingIntent.getService(this, icon, new Intent(this, MusicService.class).setAction(code), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Action.Builder(Icon.createWithResource(this, icon), text, press).build();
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

    @Override public void onTaskRemoved(Intent root) { stopSelf(); } // приложение смахнули

    @Override public void onDestroy() {
        main.removeCallbacksAndMessages(null);
        unregisterReceiver(unplugged);
        if (awake.isHeld()) awake.release();
        session.release();
        session = null;
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
