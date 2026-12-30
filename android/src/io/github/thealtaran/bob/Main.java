package io.github.thealtaran.bob;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** boB's own web page as an app. Everything on it comes from the server, so this needs no update when the server gets one. */
public class Main extends Activity {
  private static final String CHANGE = "io.github.thealtaran.bob.CHANGE";
  // "Hey Bob" only listens while the app is on screen. These use names from buddy/page.html: a test checks they're there.
  private static final String DEAF = "try { closeEar(); wakeOn = false; showWake(); } catch (e) {}";
  private static final String HEAR = "try { wakeOn = localStorage.getItem('wake') === 'on'; showWake(); openEar(); } catch (e) {}";
  private static final String CLOSE = "(() => { const d = document.querySelector('dialog[open]'); d?.close(); return !!d; })()";

  private SharedPreferences saved;
  private WebView web;
  private View asking;
  private EditText address;
  private TextView note;
  private String trying = "";  // the address being opened
  private boolean failed, open;
  static volatile boolean shown;  // on screen: then the page rings, and the phone needn't
  private final List<PermissionRequest> waiting = new ArrayList<>();

  @Override protected void onCreate(Bundle state) {
    super.onCreate(state);
    saved = getSharedPreferences("bob", MODE_PRIVATE);
    FrameLayout all = new FrameLayout(this);
    all.setBackgroundColor(getColor(R.color.back));
    web = page();
    asking = question();
    all.addView(web);
    all.addView(asking);
    setContentView(all);
    if (Build.VERSION.SDK_INT >= 30) {  // stay clear of the system's bars, the camera and the keyboard
      getWindow().setDecorFitsSystemWindows(false);
      all.setOnApplyWindowInsetsListener((v, insets) -> {
        Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
        v.setPadding(i.left, i.top, i.right, i.bottom);
        return WindowInsets.CONSUMED;
      });
    }
    String known = saved.getString("address", "");
    if (known.isEmpty() || CHANGE.equals(getIntent().getAction())) ask("");
    else go(known);
  }

  @Override protected void onNewIntent(Intent intent) {
    super.onNewIntent(intent);
    if (CHANGE.equals(intent.getAction())) ask("");
  }

  // --- the page ---

  private WebView page() {
    WebView w = new WebView(this);
    w.setBackgroundColor(getColor(R.color.back));
    WebSettings s = w.getSettings();
    s.setJavaScriptEnabled(true);
    s.setDomStorageEnabled(true);
    s.setMediaPlaybackRequiresUserGesture(false);  // so reminders can be heard without a tap first
    s.setAllowFileAccess(false);
    s.setAllowContentAccess(false);
    CookieManager.getInstance().setAcceptThirdPartyCookies(w, false);
    w.setWebViewClient(new WebViewClient() {
      @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
        if (ours(r.getUrl())) return false;
        if (r.isForMainFrame() && r.hasGesture()) {
          try { startActivity(new Intent(Intent.ACTION_VIEW, r.getUrl()).addCategory(Intent.CATEGORY_BROWSABLE)); }
          catch (ActivityNotFoundException e) { /* nothing here can open it */ }
          return true;
        }
        if (r.isForMainFrame()) fail("That address leads somewhere else: " + r.getUrl().getHost());
        return true;
      }

      @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
        if (r.isForMainFrame()) fail(e.getErrorCode() == ERROR_HOST_LOOKUP ? "I can't find that address. Is the phone online, and is it spelled right?"
            : "I can't reach boB there. If he only answers at home, connect to your Wi-Fi or VPN first.");
      }

      @Override public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse e) {
        if (r.isForMainFrame()) fail(e.getStatusCode() >= 500 ? "Something answered, but boB isn't running behind it (" + e.getStatusCode() + ")."
            : "Something answered, but it wouldn't let me in (" + e.getStatusCode() + ").");
      }

      @Override public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
        h.cancel();  // never carry on: someone could be listening in
        fail("This phone doesn't trust the certificate at that address.");
      }

      @Override public void onPageCommitVisible(WebView v, String url) {
        if (failed || trying.isEmpty() || !ours(Uri.parse(url))) return;
        open = true;
        Uri at = Uri.parse(url);
        saved.edit().putString("address", trying).putString("page", at.getScheme() + "://" + at.getEncodedAuthority()).apply();
        signedIn(url);
        asking.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
      }

      @Override public void onPageFinished(WebView v, String url) {
        if (!shown) v.evaluateJavascript(DEAF, null);  // they left while it was loading
      }

      @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
        recreate();  // Android took its memory back, or it crashed: start again
        return true;
      }
    });
    w.setWebChromeClient(new WebChromeClient() {
      @Override public void onPermissionRequest(PermissionRequest r) {
        boolean sound = r.getResources().length == 1 && PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r.getResources()[0]);
        if (!sound || !ours(r.getOrigin())) r.deny();
        else if (mayHear()) r.grant(r.getResources());
        else {
          waiting.add(r);
          if (waiting.size() == 1) requestPermissions(new String[] { Manifest.permission.RECORD_AUDIO }, 1);
        }
      }

      @Override public void onPermissionRequestCanceled(PermissionRequest r) { waiting.remove(r); }
    });
    return w;
  }

  /** Once they're signed in, reminders ring on this phone too, if they allow it. */
  private void signedIn(String url) {
    String cookies = CookieManager.getInstance().getCookie(url);
    if (cookies == null || !cookies.matches("(?s).*\\b(__Host-bob|bob_session)=.*")) return;
    if (!Rings.allowed(this) && !saved.getBoolean("asked", false) && waiting.isEmpty()) {
      saved.edit().putBoolean("asked", true).apply();
      requestPermissions(new String[] { Manifest.permission.POST_NOTIFICATIONS }, 2);
    }
    Sync.start(this);
  }

  private boolean mayHear() { return checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED; }

  @Override public void onRequestPermissionsResult(int code, String[] names, int[] results) {
    if (code != 1) return;
    List<PermissionRequest> all = new ArrayList<>(waiting);
    waiting.clear();
    for (PermissionRequest r : all) if (mayHear()) r.grant(r.getResources()); else r.deny();
  }

  /** The same machine. A proxy may send http on to https, so that may differ. */
  private boolean ours(Uri url) {
    String host = Uri.parse(trying).getHost();
    return host != null && host.equalsIgnoreCase(url.getHost()) && ("https".equals(url.getScheme()) || "http".equals(url.getScheme()) && trying.startsWith("http:"));
  }

  private void go(String to) {
    trying = to;
    failed = open = false;
    note.setText("Connecting…");
    address.setText(to);
    asking.setVisibility(View.VISIBLE);
    web.setVisibility(View.INVISIBLE);
    web.loadUrl(to + "/");
  }

  private void fail(String why) {
    failed = true;
    web.stopLoading();
    ask(why);
  }

  // --- where is he? ---

  private void ask(String why) {
    open = false;
    if (address.getText().length() == 0) address.setText(saved.getString("address", ""));
    note.setText(why);
    asking.setVisibility(View.VISIBLE);
    web.setVisibility(View.INVISIBLE);
  }

  private View question() {
    int gap = Math.round(20 * getResources().getDisplayMetrics().density);
    LinearLayout list = new LinearLayout(this);
    list.setOrientation(LinearLayout.VERTICAL);
    list.setGravity(Gravity.CENTER_VERTICAL);
    list.setPadding(gap, gap, gap, gap);
    TextView title = new TextView(this), help = new TextView(this);
    title.setText("Where is boB?");
    title.setTextSize(26);
    title.setTextColor(Color.WHITE);
    help.setText("Type the address you open him with in a browser. Use the https:// one if you have it: Android only allows the microphone there.");
    help.setTextSize(15);
    help.setPadding(0, gap / 2, 0, gap / 2);
    address = new EditText(this);
    address.setHint("https://bob.example.com");
    address.setContentDescription("Address");
    address.setSingleLine(true);
    address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
    address.setImeOptions(EditorInfo.IME_ACTION_GO);
    address.setOnEditorActionListener((v, action, event) -> { connect(); return true; });
    Button go = new Button(this);
    go.setText("Connect");
    go.setAllCaps(false);
    go.setOnClickListener(v -> connect());
    note = new TextView(this);
    note.setTextSize(15);
    note.setTextColor(0xffffc4a8);
    note.setPadding(0, gap / 2, 0, 0);
    note.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
    for (View v : new View[] { title, help, address, go, note }) list.addView(v, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
    ScrollView scroll = new ScrollView(this);
    scroll.setFillViewport(true);
    scroll.setDefaultFocusHighlightEnabled(false);  // it would tint the whole screen
    scroll.setBackgroundColor(getColor(R.color.back));
    scroll.addView(list);
    return scroll;
  }

  private void connect() {
    String to = tidy(address.getText().toString());
    if (to == null) { note.setText("That doesn't look like an address. Try something like https://bob.example.com or 192.168.1.20:8090"); return; }
    getSystemService(InputMethodManager.class).hideSoftInputFromWindow(address.getWindowToken(), 0);
    go(to);
  }

  /** "192.168.1.20" as "http://192.168.1.20:8090", and "bob.example.com" as "https://bob.example.com". Null if it isn't an address. */
  static String tidy(String text) {
    text = text.trim();
    boolean guessed = !text.contains("://");
    Uri url = Uri.parse(guessed ? "http://" + text : text);
    String host = url.getHost(), scheme = url.getScheme() == null ? "" : url.getScheme().toLowerCase(Locale.ROOT);
    if (host == null || !host.matches("[A-Za-z0-9._-]+|\\[[0-9A-Fa-f:.]+\\]") || !scheme.matches("https?") || url.getUserInfo() != null) return null;
    int port = url.getPort();
    if (guessed) {
      boolean near = !host.contains(".") || host.matches("[0-9.]+") || host.startsWith("[") || host.matches("(?i).*\\.(local|lan|home\\.arpa)");
      if (near && port < 0) port = 8090;
      else if (!near && port < 0) scheme = "https";
    }
    return scheme + "://" + host.toLowerCase(Locale.ROOT) + (port < 0 ? "" : ":" + port);
  }

  // --- coming and going ---

  @Override protected void onStart() {
    super.onStart();
    shown = true;
    getSystemService(NotificationManager.class).cancelAll();  // it's all on the page
    if (open) web.evaluateJavascript(HEAR, null);
    else if (failed && !trying.isEmpty()) go(trying);  // perhaps the Wi-Fi is back
  }

  @Override protected void onStop() {
    shown = false;
    web.evaluateJavascript(DEAF, null);
    CookieManager.getInstance().flush();  // stay signed in
    if (open) Sync.start(this);  // they may just have set a timer
    super.onStop();
  }

  @Override protected void onDestroy() {
    ((ViewGroup) web.getParent()).removeView(web);
    web.destroy();
    super.onDestroy();
  }

  @Override public void onBackPressed() {
    if (!open) { moveTaskToBack(true); return; }
    web.evaluateJavascript(CLOSE, closed -> { if (!"true".equals(closed)) moveTaskToBack(true); });
  }
}
