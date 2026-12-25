package app.offloop;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.widget.RemoteViews;

/** Виджет: что играет и кнопки. Работает и когда Offloop закрыт. */
public class Widget extends AppWidgetProvider {
    @Override public void onUpdate(Context context, AppWidgetManager manager, int[] ids) { draw(context); }

    static void draw(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        ComponentName me = new ComponentName(context, Widget.class);
        if (manager == null || manager.getAppWidgetIds(me).length == 0) return;
        SharedPreferences saved = MusicService.saved(context);
        boolean playing = MusicService.live != null && MusicService.live.playing;
        RemoteViews view = new RemoteViews(context.getPackageName(), R.layout.widget);
        view.setTextViewText(R.id.title, saved.getString("title", "Offloop"));
        view.setTextViewText(R.id.artist, saved.getString("artist", context.getString(R.string.surprise)));
        if (MusicService.cover != null) view.setImageViewBitmap(R.id.cover, MusicService.cover);
        else view.setImageViewResource(R.id.cover, R.mipmap.icon);
        view.setImageViewResource(R.id.toggle, playing ? R.drawable.pause : R.drawable.play);
        view.setContentDescription(R.id.toggle, context.getString(playing ? R.string.pause : R.string.play));
        view.setOnClickPendingIntent(R.id.prev, MusicService.press(context, MusicService.PREV));
        view.setOnClickPendingIntent(R.id.toggle, MusicService.press(context, MusicService.TOGGLE));
        view.setOnClickPendingIntent(R.id.next, MusicService.press(context, MusicService.NEXT));
        view.setOnClickPendingIntent(R.id.widget, PendingIntent.getActivity(context, 0, new Intent(context, MainActivity.class), PendingIntent.FLAG_IMMUTABLE));
        manager.updateAppWidget(me, view);
    }
}
