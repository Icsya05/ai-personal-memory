package app.shiyi.memory;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.view.*;
import android.webkit.*;
import android.widget.Toast;
import java.io.*;
import java.util.concurrent.*;
import org.json.*;

public class MainActivity extends Activity {
    private WebView web;
    private Engine engine;
    private final ExecutorService pool=Executors.newSingleThreadExecutor();
    private static final String ROOT="https://app.shiyi.invalid/";
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        try{engine=new Engine(new File(getFilesDir(),"memories.json"));}
        catch(Exception e){Toast.makeText(this,"本机库无法读取，已停止写入",Toast.LENGTH_LONG).show();finish();return;}
        web=new WebView(this);
        web.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());
            return i;
        });
        setContentView(web);
        WebSettings ws=web.getSettings();
        ws.setJavaScriptEnabled(true);ws.setAllowFileAccess(false);ws.setAllowContentAccess(false);
        ws.setSaveFormData(false);ws.setDomStorageEnabled(false);ws.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest req){return true;}
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest req){
                String path=req.getUrl().toString();
                if(path.equals(ROOT+"index.html")||path.equals(ROOT+"mobile.js")||path.equals(ROOT+"mobile.css")){
                    String type=path.endsWith(".js")?"application/javascript":path.endsWith(".css")?"text/css":"text/html";
                    try{return new WebResourceResponse(type,"UTF-8",getAssets().open(path.substring(ROOT.length())));}
                    catch(IOException ignored){}
                }
                return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));
            }
        });
        web.setWebChromeClient(new WebChromeClient());
        web.addJavascriptInterface(new Bridge(),"Handset");
        web.loadUrl(ROOT+"index.html");
    }
    void js(String s){runOnUiThread(()->{if(web!=null)web.evaluateJavascript(s,null);});}
    public final class Bridge {
        @JavascriptInterface public void send(int id,String op,String json){
            pool.execute(()->{
                try{
                    JSONObject response=engine.run(op,new JSONObject(json));
                    js("receive("+id+","+JSONObject.quote(response.toString())+",false)");
                }catch(Exception e){
                    String msg=e instanceof IOException&&e.getMessage()!=null&&e.getMessage().matches("^[\\u4e00-\\u9fa5].{0,90}$")?e.getMessage():"操作失败，请检查连接、权限、日期和模型配置";
                    js("receive("+id+","+JSONObject.quote(msg)+",true)");
                }
            });
        }
        @JavascriptInterface public void share(String value){
            runOnUiThread(()->{
                Intent send=new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,value);
                startActivity(Intent.createChooser(send,"选择 ChatGPT 或其他应用"));
            });
        }
        @JavascriptInterface public void copy(String value){
            runOnUiThread(()->{
                ClipData clip=ClipData.newPlainText("拾忆",value);
                android.os.PersistableBundle extras=new android.os.PersistableBundle();
                extras.putBoolean("android.content.extra.IS_SENSITIVE",true);
                clip.getDescription().setExtras(extras);
                ((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(clip);
            });
        }
        @JavascriptInterface public void scan(){
            runOnUiThread(()->{
                if(checkSelfPermission(android.Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED)openScanner();
                else requestPermissions(new String[]{android.Manifest.permission.CAMERA},2);
            });
        }
    }
    private void openScanner(){startActivityForResult(new Intent(this,ScanActivity.class),3);}
    @Override public void onRequestPermissionsResult(int r,String[] p,int[] g){
        super.onRequestPermissionsResult(r,p,g);
        if(r==2&&g.length>0&&g[0]==PackageManager.PERMISSION_GRANTED)openScanner();
    }
    @Override protected void onActivityResult(int r,int code,Intent data){
        super.onActivityResult(r,code,data);
        if(r==3&&code==RESULT_OK)js("scanned("+JSONObject.quote(data.getStringExtra("code"))+")");
    }
    @Override protected void onResume(){super.onResume();if(web!=null)js("if(window.reloadRows)reloadRows()");}
    @Override public void onBackPressed(){
        if(web==null){finish();return;}
        web.evaluateJavascript("window.backPage && backPage()",r->{if(!"true".equals(r))moveTaskToBack(true);});
    }
    @Override public void onDestroy(){
        if(engine!=null)engine.destroy();
        pool.shutdownNow();
        if(web!=null){web.removeJavascriptInterface("Handset");web.destroy();web=null;}
        super.onDestroy();
    }
}
