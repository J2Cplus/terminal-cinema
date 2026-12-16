package org.terminalcinema.arcade.preview;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.*;
import android.view.ViewGroup;
import android.widget.*;
import android.view.View;

public final class MainActivity extends Activity {
    private WebView web;
    private TextView status;
    private String host;
    private boolean approved;
    private static final int BG=Color.rgb(17,19,24);
    private static final int FG=Color.rgb(239,241,244);
    private static Uri valid(String raw) {
        if(raw==null || raw.length()>2048 || raw.matches("(?s).*\\s.*")) return null;
        Uri u=Uri.parse(raw);
        if(!"https".equals(u.getScheme()) || u.getHost()==null || u.getUserInfo()!=null || (u.getPort()!=-1 && u.getPort()!=443))return null;
        return u;
    }
    private boolean permitted(Uri u) {
        return u!=null && valid(u.toString())!=null && host!=null && host.equalsIgnoreCase(u.getHost());
    }
    private void open(Intent intent) {
        String raw=intent.getStringExtra("url");
        if(raw==null)raw=getPreferences(MODE_PRIVATE).getString("lastUrl",null);
        Uri u=valid(raw);
        approved=false;host=null;
        if(u==null){status.setText("Set an HTTPS link in Terminal Cinema, then open Games.");return;}
        final String url=u.toString();
        final String domain=u.getHost();
        new android.app.AlertDialog.Builder(this).setTitle("Open online games?")
            .setMessage("Website: "+domain+"\nThis external site runs its own code and uses your network.")
            .setNegativeButton("Cancel",(d,w)->finish())
            .setPositiveButton("Open",(d,w)->{host=domain;approved=true;getPreferences(MODE_PRIVATE).edit().putString("lastUrl",url).apply();status.setText(domain);web.loadUrl(url);}).show();
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setBackgroundColor(BG);
        LinearLayout bar=new LinearLayout(this);bar.setOrientation(LinearLayout.HORIZONTAL);bar.setBackgroundColor(BG);
        status=new TextView(this);status.setTextColor(FG);status.setPadding(12,12,12,12);status.setText("Cinema Arcade");
        bar.addView(status,new LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1));
        Button reload=new Button(this);reload.setText("Reload");reload.setOnClickListener(v->{if(approved)web.reload();});bar.addView(reload);
        Button exit=new Button(this);exit.setText("Close");exit.setOnClickListener(v->finish());bar.addView(exit);
        root.addView(bar,new LinearLayout.LayoutParams(-1,-2));
        web=new WebView(this);web.setBackgroundColor(BG);
        root.addView(web,new LinearLayout.LayoutParams(-1,0,1));setContentView(root);
        WebSettings s=web.getSettings();
        s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);s.setAllowContentAccess(false);
        s.setAllowFileAccessFromFileURLs(false);s.setAllowUniversalAccessFromFileURLs(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setJavaScriptCanOpenWindowsAutomatically(false);s.setSupportMultipleWindows(false);
        s.setMediaPlaybackRequiresUserGesture(true);
        if(android.os.Build.VERSION.SDK_INT>=26)s.setSafeBrowsingEnabled(true);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        WebView.setWebContentsDebuggingEnabled(false);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){
                Uri u=r.getUrl();boolean ok=approved && (r.isForMainFrame()?permitted(u):"https".equals(u.getScheme()));
                if(!ok && r.isForMainFrame())status.setText("Navigation blocked: use the configured HTTPS site.");
                return !ok;
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v,String url){return !approved||!permitted(Uri.parse(url));}
            @Override public void onReceivedSslError(WebView v,SslErrorHandler h,android.net.http.SslError e){h.cancel();status.setText("Secure connection failed.");}
            @Override public void onReceivedError(WebView v,WebResourceRequest r,WebResourceError e){if(r.isForMainFrame())status.setText("Could not load website. Check connection and reload.");}
            @Override public void onReceivedHttpError(WebView v,WebResourceRequest r,WebResourceResponse e){if(r.isForMainFrame())status.setText("Website returned HTTP "+e.getStatusCode());}
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public void onPermissionRequest(PermissionRequest request){request.deny();}
            @Override public void onGeolocationPermissionsShowPrompt(String origin,GeolocationPermissions.Callback callback){callback.invoke(origin,false,false);}
        });
        open(getIntent());
    }
    @Override public void onNewIntent(Intent i){super.onNewIntent(i);setIntent(i);web.stopLoading();open(i);}
    @Override public void onBackPressed(){if(approved && web.canGoBack())web.goBack();else finish();}
    @Override protected void onPause(){web.onPause();CookieManager.getInstance().flush();super.onPause();}
    @Override protected void onResume(){super.onResume();if(web!=null)web.onResume();}
    @Override protected void onDestroy(){if(web!=null){web.stopLoading();web.destroy();}super.onDestroy();}
}
