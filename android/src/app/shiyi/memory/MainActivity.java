package app.shiyi.memory;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.view.*;
import android.webkit.*;
import android.widget.Toast;
import java.io.*;
import java.time.LocalDate;
import java.util.concurrent.*;
import org.json.*;

public class MainActivity extends Activity {
    private WebView web;
    private Engine engine;
    private LocalHistory history, cloudStore;
    private TaskStore tasks;
    private Updates updater;
    private final ExecutorService updatePool=Executors.newSingleThreadExecutor();
    private char[] secret;
    private static final int EXPORT=41, IMPORT=42, TASK_EXPORT=43, TASK_IMPORT=44;
    private final ExecutorService pool=Executors.newSingleThreadExecutor();
    private static final String ROOT="https://app.shiyi.invalid/";
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        try(InputStream rules=getAssets().open("methods.json"); InputStream guide=getAssets().open("transfer.json")){
            engine=new Engine(new File(getFilesDir(),"memories.json"));
            engine.loadRules(rules);
            engine.loadTransfer(guide);
        }
        catch(Exception e){Toast.makeText(this,"本机库无法读取，已停止写入",Toast.LENGTH_LONG).show();finish();return;}
        history=new LocalHistory(getFilesDir());
        engine.history=history;
        cloudStore=new LocalHistory(getFilesDir(),"cloud.bin");
        LocalHistory taskFile=new LocalHistory(getFilesDir(),"tasks.bin");
        tasks=new TaskStore(new TaskStore.Disk(){
            public byte[] load() throws Exception {return taskFile.exists()?taskFile.read():null;}
            public void save(byte[] data)throws Exception {taskFile.save(data);}
        });
        try{updater=new Updates(this);}catch(Exception ignored){}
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
                if(path.matches("https://[a-z0-9]{20}\\.supabase\\.co/(auth/v1/|rest/v1/rpc/).*"))return null;
                if(path.equals(ROOT+"cloud.css")||path.equals(ROOT+"cloud.js")||path.equals(ROOT+"update.js")||path.equals(ROOT+"index.html")||path.equals(ROOT+"tasks.js")||path.equals(ROOT+"mobile.js")||path.equals(ROOT+"mobile.css")){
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
    private JSONObject account()throws Exception{
        return cloudStore.exists()?new JSONObject(new String(cloudStore.read(),"UTF-8")):new JSONObject();
    }
    private JSONObject dispatch(String op,JSONObject in)throws Exception{
        if(op.equals("taskHandoff"))return taskHandoff(in);
        if(op.equals("cloudSession")){
            JSONObject old=account();
            if(!in.has("binding"))return old;
            if(in.getString("binding").isEmpty()||!old.optString("binding",in.getString("binding")).equals(in.getString("binding")))
                throw new IOException("本机记忆库已绑定其他账号");
            if(!old.optString("generation").equals(in.optString("previous")))throw new IOException("账号状态已变更");
            cloudStore.save(in.toString().getBytes("UTF-8"));
            return Engine.obj("ok",true);
        }
        if(op.equals("cloudTaskcommit")&&!account().optBoolean("taskEnabled"))
            throw new IOException("长任务同步未开启");
        if(op.equals("cloudCommit")||op.equals("cloudTaskcommit")){
            JSONObject current=account();
            if(!current.has("key")||!current.getString("generation").equals(in.optString("generation")))
                throw new IOException("账号状态已变更");
        }
        if(op.equals("cloudTaskcommit")||op.equals("cloudTasks")||op.equals("cloudTaskstamp")||op.equals("taskSave")||op.equals("taskRemove"))
            return tasks.run(op,in);
        return engine.run(op,in);
    }
    private JSONObject taskHandoff(JSONObject in)throws Exception{
        String action=in.getString("action"),context=in.getString("context"),question=in.optString("question");
        String value=context+(question.isEmpty()?"":"\\n\\n"+question);
        if(context.trim().isEmpty()||value.length()>1200)throw new IOException("任务预览及问题合计最多 1200 字符。");
        if("ask".equals(action)){
            if(!"gpt".equals(in.optString("provider"))&&!"deep".equals(in.optString("provider")))
                throw new IOException("请选择模型服务。");
            tasks.checkHandoff(in,LocalDate.now());
            return Engine.ask(in);
        }
        if(!"copy".equals(action)&&!"share".equals(action))throw new IOException("无效的接续操作。");
        FutureTask<JSONObject> send=new FutureTask<>(()->{
            if(isFinishing()||isDestroyed())throw new IOException("页面已关闭，请重新预览。");
            synchronized(tasks){
                tasks.checkHandoff(in,LocalDate.now());
                if("copy".equals(action))copyText(value);else shareText(value);
            }
            return Engine.obj("ok",true);
        });
        runOnUiThread(send);
        try{return send.get();}
        catch(ExecutionException e){
            if(e.getCause() instanceof IOException)throw (IOException)e.getCause();
            throw e;
        }
    }
    private void shareText(String value){
        Intent send=new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,value);
        startActivity(Intent.createChooser(send,"选择 ChatGPT 或其他应用"));
    }
    private void copyText(String value){
        ClipData clip=ClipData.newPlainText("拾忆",value);
        android.os.PersistableBundle extras=new android.os.PersistableBundle();
        extras.putBoolean("android.content.extra.IS_SENSITIVE",true);
        clip.getDescription().setExtras(extras);
        ((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(clip);
    }
    public final class Bridge {
        private StringBuilder incoming;
        private int pendingId;
        private String pendingOp;
        // Each WebView call sequence runs synchronously, before the next JS event.
        @JavascriptInterface public synchronized void sendPiece(int id,String op,String data,boolean first,boolean last){
            if(first){pendingId=id;pendingOp=op;incoming=new StringBuilder();}
            if(incoming==null||pendingId!=id||!op.equals(pendingOp)||incoming.length()+data.length()>16*1024*1024){
                incoming=null;
                js("receive("+id+",'数据过大或传输中断，请分批操作',true)");
                return;
            }
            incoming.append(data);
            if(last){String body=incoming.toString();incoming=null;send(id,op,body);}
        }
        @JavascriptInterface public void send(int id,String op,String json){
            (op.startsWith("update")?updatePool:pool).execute(()->{
                try{
                    JSONObject response=op.startsWith("update")?(updater==null?Engine.obj("current","unknown","enabled",false):updater.dispatch(op,new JSONObject(json))):dispatch(op,new JSONObject(json));
                    String result=response.toString();
                    for(int start=0;start<result.length();){
                        int end=Math.min(result.length(),start+48000);
                        if(end<result.length()&&Character.isHighSurrogate(result.charAt(end-1)))end--;
                        js("receivePart("+id+","+JSONObject.quote(result.substring(start,end))+","+(end==result.length())+")");
                        start=end;
                    }
                }catch(Exception e){
                    String msg=e instanceof IOException&&e.getMessage()!=null&&e.getMessage().matches("^[\\u4e00-\\u9fa5].{0,90}$")?e.getMessage():"操作失败，请检查连接、权限、日期和模型配置";
                    js("receive("+id+","+JSONObject.quote(msg)+",true)");
                }
            });
        }
        @JavascriptInterface public void archive(boolean export,String password){selectArchive(export,password,false);}
        @JavascriptInterface public void taskArchive(boolean export,String password){selectArchive(export,password,true);}
        private void selectArchive(boolean export,String password,boolean task){
            runOnUiThread(()->{
                if(secret!=null||isFinishing()||isDestroyed())return;
                secret=password.toCharArray();
                Intent choice=new Intent(export?Intent.ACTION_CREATE_DOCUMENT:Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType(export?"application/octet-stream":"*/*");
                if(export)choice.putExtra(Intent.EXTRA_TITLE,(task?"Shiyi-Tasks-":"Shiyi-Android-")+java.time.LocalDate.now()+".shiyi");
                try{startActivityForResult(choice,task?(export?TASK_EXPORT:TASK_IMPORT):(export?EXPORT:IMPORT));}
                catch(ActivityNotFoundException e){forget();notice("系统未提供文件选择器");}
            });
        }
        @JavascriptInterface public void previous(){
            pool.execute(()->{
                try{confirmRestore(engine.preview(history.read()));}
                catch(Exception e){failure(e);}
            });
        }
        @JavascriptInterface public void share(String value){runOnUiThread(()->shareText(value));}
        @JavascriptInterface public void copy(String value){runOnUiThread(()->copyText(value));}
        @JavascriptInterface public void scan(){
            runOnUiThread(()->{
                if(checkSelfPermission(android.Manifest.permission.CAMERA)==PackageManager.PERMISSION_GRANTED)openScanner();
                else requestPermissions(new String[]{android.Manifest.permission.CAMERA},2);
            });
        }
    }
    private void forget(){
        if(secret!=null)java.util.Arrays.fill(secret,'\0');
        secret=null;
    }
    private void notice(String message){
        runOnUiThread(()->{if(web!=null)Toast.makeText(this,message,Toast.LENGTH_LONG).show();});
    }
    private void failure(Exception e){
        String msg=e.getMessage();
        notice(e instanceof IOException&&msg!=null&&msg.matches("^[\\u4e00-\\u9fa5].{0,80}$")
            ?msg:"未完成操作，请检查备份、密码、文件权限或可用空间");
    }
    private void confirmRestore(Engine.Preview preview){
        runOnUiThread(()->{
            if(isDestroyed()||isFinishing())return;
            new AlertDialog.Builder(this).setTitle("恢复 "+preview.count+" 条手机记忆？")
                .setMessage("将替换当前手机库，恢复的记录默认不分享给 AI。再次同步时与云端合并，已删记录用新编号恢复，有冲突的备份版本留在历史。")
                .setNegativeButton("取消",null).setPositiveButton("确定恢复",(d,i)->pool.execute(()->{
                    try{if(account().has("key"))throw new IOException("请先退出云同步再恢复本机备份");engine.restore(preview);js("tab('local')");notice("手机记忆已恢复");}
                    catch(Exception e){failure(e);}
                })).show();
        });
    }
    private void handleFile(int request,android.net.Uri uri,char[] pass){
        try{
            if(!"content".equals(uri.getScheme()))throw new IOException("请通过系统文件选择器选择文件");
            if(request==EXPORT||request==TASK_EXPORT){
                byte[] bytes=request==TASK_EXPORT?tasks.exportArchive(pass):engine.exportArchive(pass);
                try(OutputStream out=getContentResolver().openOutputStream(uri,"wt")){
                    if(out==null)throw new IOException("无法写入此位置");
                    out.write(bytes);out.flush();
                }
                notice("已保存加密副本，请确认网盘同步状态");
            }else{
                try(InputStream in=getContentResolver().openInputStream(uri)){
                    if(in==null)throw new IOException("无法读取文件");
                    ByteArrayOutputStream bytes=new ByteArrayOutputStream();
                    byte[] buf=new byte[8192];
                    int n;
                    while((n=in.read(buf))!=-1){
                        if(bytes.size()+n>Archive.MAX+52)throw new IOException("文件超过八兆");
                        bytes.write(buf,0,n);
                    }
                    if(request==TASK_IMPORT){
                        TaskStore.Preview preview=tasks.preview(bytes.toByteArray(),pass);
                        runOnUiThread(()->{
                            if(isFinishing()||isDestroyed())return;
                            new AlertDialog.Builder(this).setTitle("恢复 "+preview.count+" 个长任务？")
                                .setMessage("将在本机新建暂停副本，保留现有任务。已开启同步时，恢复的副本也会上传。")
                                .setNegativeButton("取消",null).setPositiveButton("恢复副本",(d,i)->pool.execute(()->{
                                    try{tasks.restore(preview);js("tab('tasks');dispatchEvent(new Event('shiyi-write'))");}
                                    catch(Exception e){failure(e);}
                                })).show();
                        });
                    }else confirmRestore(engine.previewArchive(bytes.toByteArray(),pass));
                }
            }
        }catch(Exception e){failure(e);}
        finally{java.util.Arrays.fill(pass,'\0');}
    }
    private void openScanner(){startActivityForResult(new Intent(this,ScanActivity.class),3);}
    @Override public void onRequestPermissionsResult(int r,String[] p,int[] g){
        super.onRequestPermissionsResult(r,p,g);
        if(r==2&&g.length>0&&g[0]==PackageManager.PERMISSION_GRANTED)openScanner();
    }
    @Override protected void onActivityResult(int r,int code,Intent data){
        super.onActivityResult(r,code,data);
        if(r==EXPORT||r==IMPORT||r==TASK_EXPORT||r==TASK_IMPORT){
            if(secret==null){notice("请重新输入密码并选择文件");return;}
            if(code!=RESULT_OK||data==null||data.getData()==null){forget();return;}
            char[] pass=secret;secret=null;
            pool.execute(()->handleFile(r,data.getData(),pass));
            return;
        }
        if(r==3&&code==RESULT_OK)js("scanned("+JSONObject.quote(data.getStringExtra("code"))+")");
    }
    @Override protected void onResume(){super.onResume();if(web!=null)js("if(window.reloadRows)reloadRows()");}
    @Override public void onBackPressed(){
        if(web==null){finish();return;}
        web.evaluateJavascript("window.backPage && backPage()",r->{if(!"true".equals(r))moveTaskToBack(true);});
    }
    @Override public void onDestroy(){
        forget();
        if(engine!=null)engine.destroy();
        pool.shutdownNow();updatePool.shutdownNow();
        if(web!=null){web.removeJavascriptInterface("Handset");web.destroy();web=null;}
        super.onDestroy();
    }
}
