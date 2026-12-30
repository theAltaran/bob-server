package io.github.thealtaran.bob;

import android.Manifest;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.util.Log;
import java.util.Calendar;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Rings reminders on the phone itself, from what Sync last fetched, so it works without a connection too. There's one alarm at a
 * time, for the first reminder that's due. While boB is on screen he says it himself, so this stays quiet.
 */
public class Rings extends BroadcastReceiver {
  private static final String REMINDERS = "reminders", NEWS = "news";
  private static final long LATE = 12 * 3600_000L;  // the phone was off: after this long there's no use in ringing

  @Override public void onReceive(Context c, Intent intent) {
    try {
      ring(c);  // an alarm, or the phone or app just started again, which clears all alarms
    } catch (JSONException e) {
      Log.w("boB", "could not ring", e);
    }
    if (intent.getAction() != null) Sync.start(c);
  }

  /** What boB has coming up, as of now. */
  static synchronized void set(Context c, JSONObject got) throws JSONException {
    SharedPreferences saved = saved(c);
    JSONObject old = new JSONObject(saved.getString("coming", "{}"));
    boolean same = old.optInt("user") == got.getInt("user");
    // One that's due this very moment is gone from the server already. Ours may still have to ring.
    if (same) ring(c);
    long last = same ? saved.getLong("told", -1) : -1, newest = Math.max(last, 0);
    JSONArray news = got.getJSONArray("news");
    for (int i = 0; i < news.length(); i++) {
      JSONObject n = news.getJSONObject(i);
      if (last >= 0 && n.getLong("id") > last && !Main.shown) show(c, NEWS, n.getInt("id"), n.getString("text"), n.getLong("at") * 1000);
      newest = Math.max(newest, n.getLong("id"));
    }
    saved.edit().putString("coming", got.toString()).putLong("told", newest).apply();
    next(c, got.getJSONArray("reminders"));
  }

  /** Signed out, or another server. */
  static synchronized void forget(Context c) {
    saved(c).edit().remove("coming").remove("told").apply();
    c.getSystemService(AlarmManager.class).cancel(alarm(c));
  }

  /** Shows what's due, and sets the alarm for what comes after. */
  private static synchronized void ring(Context c) throws JSONException {
    JSONObject coming = new JSONObject(saved(c).getString("coming", "{}"));
    JSONArray all = coming.optJSONArray("reminders"), left = new JSONArray();
    if (all == null) return;
    long now = System.currentTimeMillis();
    for (int i = 0; i < all.length(); i++) {
      JSONObject r = all.getJSONObject(i);
      long due = r.getLong("due") * 1000;
      if (due <= now) {
        String text = r.getString("text");
        if (!Main.shown && now - due < LATE) show(c, REMINDERS, r.getInt("id"), text.equals("timer") ? "⏰ Time's up!" : "⏰ " + text, due);
        String repeat = r.optString("repeat");
        if (repeat.isEmpty()) continue;
        r.put("due", again(due, repeat, now) / 1000);
      }
      left.put(r);
    }
    saved(c).edit().putString("coming", coming.put("reminders", left).toString()).apply();
    next(c, left);
  }

  /** The same time of day, also when the clocks change. */
  private static long again(long due, String repeat, long now) {
    Calendar day = Calendar.getInstance();
    day.setTimeInMillis(due);
    while (day.getTimeInMillis() <= now) day.add(Calendar.DATE, repeat.equals("weekly") ? 7 : 1);
    return day.getTimeInMillis();
  }

  private static void next(Context c, JSONArray all) throws JSONException {
    long first = Long.MAX_VALUE;
    for (int i = 0; i < all.length(); i++) first = Math.min(first, all.getJSONObject(i).getLong("due") * 1000);
    AlarmManager alarms = c.getSystemService(AlarmManager.class);
    if (first == Long.MAX_VALUE) alarms.cancel(alarm(c));
    else if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, first, alarm(c));
    else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, first, alarm(c));  // a few minutes late is better than never
  }

  private static PendingIntent alarm(Context c) {
    return PendingIntent.getBroadcast(c, 0, new Intent(c, Rings.class), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
  }

  private static SharedPreferences saved(Context c) { return c.getSharedPreferences("bob", Context.MODE_PRIVATE); }

  static boolean allowed(Context c) {
    return Build.VERSION.SDK_INT < 33 || c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
  }

  private static void show(Context c, String channel, int id, String text, long at) {
    NotificationManager to = c.getSystemService(NotificationManager.class);
    to.createNotificationChannel(new NotificationChannel(REMINDERS, "Reminders and timers", NotificationManager.IMPORTANCE_HIGH));
    to.createNotificationChannel(new NotificationChannel(NEWS, "News, like a movie that's ready", NotificationManager.IMPORTANCE_DEFAULT));
    Intent open = new Intent(c, Main.class).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    to.notify(channel, id, new Notification.Builder(c, channel).setSmallIcon(R.drawable.note).setColor(c.getColor(R.color.mood)).setContentTitle("boB").setContentText(text)
        .setStyle(new Notification.BigTextStyle().bigText(text)).setCategory(channel.equals(REMINDERS) ? Notification.CATEGORY_REMINDER : Notification.CATEGORY_STATUS)
        .setWhen(at).setShowWhen(true).setAutoCancel(true).setContentIntent(PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE)).build());
  }
}
