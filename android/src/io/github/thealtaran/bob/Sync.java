package io.github.thealtaran.bob;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.util.Log;
import android.webkit.CookieManager;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Fetches the coming reminders now and then, so the phone can ring by itself when the app isn't open. Android allows this every 15 minutes at most. */
public class Sync extends JobService {
  private static final int OFTEN = 1, NOW = 2, MOST = 500_000;

  static void start(Context c) {
    JobScheduler jobs = c.getSystemService(JobScheduler.class);
    if (jobs.getPendingJob(OFTEN) == null) jobs.schedule(job(c, OFTEN).setPeriodic(15 * 60_000).setPersisted(true).build());
    jobs.schedule(job(c, NOW).setOverrideDeadline(60_000).build());
  }

  private static JobInfo.Builder job(Context c, int id) {
    return new JobInfo.Builder(id, new ComponentName(c, Sync.class)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
  }

  @Override public boolean onStartJob(JobParameters job) {
    SharedPreferences saved = getSharedPreferences("bob", MODE_PRIVATE);
    String at = saved.getString("page", "");  // where the page really is, after any redirect
    String cookie = at.isEmpty() ? null : CookieManager.getInstance().getCookie(at + "/");
    if (cookie == null) {
      Rings.forget(this);
      return false;
    }
    new Thread(() -> {
      try {
        JSONObject got = fetch(at, cookie);
        // Perhaps they went to another server meanwhile.
        if (at.equals(saved.getString("page", ""))) {
          if (got == null) Rings.forget(this);  // signed out
          else Rings.set(this, got);
        }
      } catch (Exception e) {  // no network, or he's off: what we knew still stands
        Log.i("boB", "no reminders fetched: " + e.getClass().getSimpleName());
      }
      jobFinished(job, false);
    }).start();
    return true;
  }

  @Override public boolean onStopJob(JobParameters job) { return true; }

  /** Null if we're signed out. */
  private static JSONObject fetch(String at, String cookie) throws java.io.IOException, JSONException {
    HttpURLConnection c = (HttpURLConnection) new URL(at + "/upcoming").openConnection();
    try {
      c.setInstanceFollowRedirects(false);  // the cookie is only for boB
      c.setConnectTimeout(15_000);
      c.setReadTimeout(15_000);
      c.setUseCaches(false);
      c.setRequestProperty("Cookie", cookie);
      int status = c.getResponseCode();
      String type = c.getContentType();
      if (type == null || !type.startsWith("application/json")) throw new java.io.IOException("not boB");  // a login page of the Wi-Fi, say
      if (status == 401) return null;
      if (status != 200) throw new java.io.IOException("status " + status);
      ByteArrayOutputStream all = new ByteArrayOutputStream();
      byte[] some = new byte[8192];
      try (InputStream in = c.getInputStream()) {
        for (int n; (n = in.read(some)) > 0; ) {
          all.write(some, 0, n);
          if (all.size() > MOST) throw new java.io.IOException("too long");
        }
      }
      JSONObject got = new JSONObject(all.toString("UTF-8"));
      return new JSONObject().put("user", got.getInt("user")).put("reminders", list(got, "reminders")).put("news", list(got, "news"));
    } finally {
      c.disconnect();
    }
  }

  private static JSONArray list(JSONObject got, String name) throws JSONException { return got.getJSONArray(name); }
}
