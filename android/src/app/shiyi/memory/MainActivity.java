package app.shiyi.memory;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.net.Uri;
import java.nio.file.*;
import java.util.*;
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
    private ReferenceStore references;
    private MaterialFiles materialFiles;
    private SafTaskMaterials safTaskMaterials;
    private TaskMaterialFolders taskFolders;
    private JSONObject pendingTaskFolder;
    private MaterialProvider.Item pendingMaterial;
    private final ExecutorService filePool=Executors.newSingleThreadExecutor();
    private Updates updater;
    private final ExecutorService updatePool=Executors.newSingleThreadExecutor();
    private char[] secret;
    private static final int EXPORT=41, IMPORT=42, TASK_EXPORT=43, TASK_IMPORT=44, MATERIAL_EXPORT=45, REFERENCE_EXPORT=46, REFERENCE_IMPORT=47, TASK_FOLDER=48;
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
        engine.tasks=tasks;
        LocalHistory referenceFile=new LocalHistory(getFilesDir(),"references.bin");
        references=new ReferenceStore(new ReferenceStore.Disk(){
            public byte[] load()throws Exception{return referenceFile.exists()?referenceFile.read():null;}
            public void save(byte[] data)throws Exception{referenceFile.save(data);}
        });

        engine.references=references;
        try{okhttp3.OkHttp.INSTANCE.initialize(getApplicationContext());materialFiles=new MaterialFiles(new File(getFilesDir(),"task-materials"),MaterialFiles.httpsTransport());}
        catch(Exception e){materialFiles=null;}
        try{
            LocalHistory directoryFile=new LocalHistory(getFilesDir(),"task-folders.bin");
            safTaskMaterials=new SafTaskMaterials(getContentResolver());
            taskFolders=new TaskMaterialFolders(tasks,new TaskStore.Disk(){
                public byte[] load()throws Exception{return directoryFile.exists()?directoryFile.read():null;}
                public void save(byte[] data)throws Exception{directoryFile.save(data);}
            },new File(getFilesDir(),"task-folder-files"),safTaskMaterials,materialFiles);
            engine.taskFolders=taskFolders;
        }catch(Exception ignored){}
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
                if(path.equals(ROOT+"reference-ui.js")||path.equals(ROOT+"reference-ui.css")||path.equals(ROOT+"shiyi-memory-rules.txt")||path.equals(ROOT+"memory-rules.js")||path.equals(ROOT+"cloud.css")||path.equals(ROOT+"cloud.js")||path.equals(ROOT+"update.js")||path.equals(ROOT+"index.html")||path.equals(ROOT+"tasks.js")||path.equals(ROOT+"mobile.js")||path.equals(ROOT+"mobile.css")){
                    String type=path.endsWith(".txt")?"text/plain":path.endsWith(".js")?"application/javascript":path.endsWith(".css")?"text/css":"text/html";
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
        if(op.equals("taskMaterialFetch"))return taskMaterialFetch(in);
        if(op.equals("taskMaterialOpen")||op.equals("taskMaterialExport"))return taskMaterialView(op,in);
        if(op.startsWith("taskFolder"))return taskFolder(op,in);
        if(op.equals("cloudSession")){
            JSONObject old=account();
            if(!in.has("binding"))return old;
            if(in.getString("binding").isEmpty()||!old.optString("binding",in.getString("binding")).equals(in.getString("binding")))
                throw new IOException("本机记忆库已绑定其他账号");
            if(!old.optString("generation").equals(in.optString("previous")))throw new IOException("账号状态已变更");
            cloudStore.save(in.toString().getBytes("UTF-8"));
            return Engine.obj("ok",true);
        }
        if(op.equals("cloudReferences")||op.equals("cloudReferencestamp")||op.equals("cloudReferencecommit")){
            JSONObject current=account();
            if(!current.has("key")||!current.optBoolean("referenceEnabled")||
               (op.equals("cloudReferencecommit")&&!current.getString("generation").equals(in.optString("generation"))))
                throw new IOException("Reference sync disabled or account changed");
            return references.run(op,in);
        }
        if(op.equals("referenceArchive")||op.equals("referenceSave")||op.equals("referenceRemove"))return references.run(op,in);
        boolean taskCommit=op.equals("cloudTaskcommit")||op.equals("cloudTasklinkcommit");
        boolean taskRead=op.equals("cloudTasklinks"), retentionRead=op.equals("cloudRetention");
        if(op.equals("cloudCommit")||taskCommit||taskRead||retentionRead||op.equals("cloudRetentionCommit")){
            JSONObject current=account();
            if(!current.has("key")||(!taskRead&&!retentionRead&&!current.getString("generation").equals(in.optString("generation"))))
                throw new IOException("账号状态已变更");
            if(!op.equals("cloudCommit")&&!retentionRead&&!current.optBoolean("taskEnabled"))
                throw new IOException("长任务同步未开启");
        }
        if(op.equals("cloudTasklinkcommit"))return engine.commitAssociations(in);
        if(op.equals("cloudTaskcommit")||op.equals("cloudTasklinks")||op.equals("cloudTasks")||
           op.equals("cloudTaskstamp")||op.equals("taskSave")||op.equals("taskRemove")){
            if(taskFolders!=null&&(op.equals("cloudTaskcommit")||op.equals("taskRemove"))){
                synchronized(tasks){
                    JSONObject result=tasks.run(op,in);
                    if(result.optBoolean("ok"))taskFolders.prune();
                    return result;
                }
            }
            return tasks.run(op,in);
        }
        return engine.run(op,in);
    }
    private JSONObject taskFolder(String op,JSONObject in)throws Exception{
        if(taskFolders==null)throw new IOException("本机资料目录不可用");
        if(op.equals("taskFolderList"))return taskFolders.list(in,false,()->{});
        if(op.equals("taskFolderDownload")||op.equals("taskFolderShare")){
            TaskMaterialFolders.Restored restored=taskFolders.download(in);
            if(op.equals("taskFolderShare")&&restored.cache!=null){
                String token=MaterialProvider.register(materialFiles.root,restored.cache.file,restored.cache.name);
                MaterialProvider.Item file=MaterialProvider.item(token);
                runOnUiThread(()->{
                    if(isFinishing()||isDestroyed())return;
                    try{
                        taskFolders.checkRestore(restored);
                        Uri uri=MaterialProvider.uri(this,token);
                        Intent share=new Intent(Intent.ACTION_SEND).setType(file.mime).putExtra(Intent.EXTRA_STREAM,uri)
                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        share.setClipData(ClipData.newRawUri(file.name,uri));
                        startActivity(Intent.createChooser(share,"分享校验后的文件"));
                    }catch(Exception e){notice("资料、任务或目录已变化，请重新核对");}
                });
            }
            taskFolders.checkRestore(restored);
            return Engine.obj("status",restored.status);
        }
        String task=in.getString("task_id"),stamp=in.getString("stamp");
        if(in.length()!=2)throw new IOException("请选择已保存的任务");
        if(op.equals("taskFolderUseManaged")||op.equals("taskFolderUnbind")){
            taskFolders.bind(task,stamp,op.equals("taskFolderUseManaged")?"managed":"","");return Engine.obj("ok",true);
        }
        if(!op.equals("taskFolderChoose"))throw new IOException("无效的目录操作");
        tasks.materialState(task,false,stamp);
        runOnUiThread(()->{
            if(isFinishing()||isDestroyed()||pendingTaskFolder!=null)return;
            pendingTaskFolder=in;
            Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).putExtra(Intent.EXTRA_LOCAL_ONLY,true).addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION|
                Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION|Intent.FLAG_GRANT_PREFIX_URI_PERMISSION);
            try{startActivityForResult(intent,TASK_FOLDER);}
            catch(ActivityNotFoundException e){pendingTaskFolder=null;notice("系统未提供目录选择器");}
        });
        return Engine.obj("ok",true);
    }
    private JSONObject taskMaterialFetch(JSONObject in)throws Exception{
        if(materialFiles==null)throw new IOException("本地资料下载组件不可用");
        if(in.length()!=5||!in.has("extract"))throw new IOException("请选择已保存的任务资料");
        JSONObject selection=new JSONObject(in.toString());boolean extract=selection.getBoolean("extract");selection.remove("extract");
        JSONObject old=tasks.materialReference(selection);
        MaterialFiles.Result result=materialFiles.download(old.optString("source"),old.optString("edition"),old.optString("title"));
        JSONObject current=tasks.materialReference(selection);
        for(String key:new String[]{"source","edition","title"})if(!old.optString(key).equals(current.optString(key)))throw new IOException("资料已变更，请重新打开");
        JSONArray list=new JSONArray();
        if(extract){
            File folder=materialFiles.extract(result);
            try(java.util.stream.Stream<Path> paths=Files.walk(folder.toPath(),30)){
                Iterator<Path> it=paths.filter(x->Files.isRegularFile(x,LinkOption.NOFOLLOW_LINKS)&&!Files.isSymbolicLink(x)).limit(101).iterator();
                int n=0;
                while(n<100&&it.hasNext()){
                    File file=it.next().toFile();String relative=folder.toPath().relativize(file.toPath()).toString();
                    list.put(materialItem(file,file.getName(),relative));n++;
                }
                return Engine.obj("files",list,"sha256",result.hash,"bytes",result.file.length(),"can_extract",true,"extracted",true,"truncated",it.hasNext());
            }
        }
        list.put(materialItem(result.file,result.name,result.name));
        return Engine.obj("files",list,"sha256",result.hash,"bytes",result.file.length(),"can_extract",result.canExtract,"extracted",false);
    }
    private JSONObject materialItem(File file,String name,String display)throws Exception{
        String token=MaterialProvider.register(materialFiles.root,file,name);
        MaterialProvider.Item item=MaterialProvider.item(token);
        return Engine.obj("token",token,"name",display,"bytes",file.length(),"openable",item.openable());
    }
    private JSONObject taskMaterialView(String op,JSONObject in)throws Exception{
        if(in.length()!=1||!in.has("token"))throw new IOException("请选择本地资料");
        String token=in.getString("token");MaterialProvider.Item item=MaterialProvider.item(token);
        if(op.equals("taskMaterialOpen")&&!item.openable())throw new IOException("此类型请另存文件，不自动运行");
        runOnUiThread(()->{
            if(isFinishing()||isDestroyed())return;
            if(op.equals("taskMaterialExport")){
                if(pendingMaterial!=null){notice("请先完成系统保存操作");return;}
                pendingMaterial=item;
                Intent choice=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType(item.mime).putExtra(Intent.EXTRA_TITLE,item.name);
                try{startActivityForResult(choice,MATERIAL_EXPORT);}
                catch(ActivityNotFoundException e){pendingMaterial=null;notice("系统未提供文件选择器");}
            }else{
                Uri uri=MaterialProvider.uri(this,token);
                Intent open=new Intent(Intent.ACTION_VIEW).setDataAndType(uri,item.mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                open.setClipData(ClipData.newRawUri(item.name,uri));
                try{startActivity(Intent.createChooser(open,"打开本地资料"));}
                catch(ActivityNotFoundException e){notice("没有可用的应用");}
            }
        });
        return Engine.obj("ok",true);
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
            // Ordinary memory can now negotiate 16 MiB ciphertext / 24 MiB clear.
            // Keep task and unrelated bridge operations at their established bounds.
            int max=(op.equals("cloudCommit")||op.equals("cloudSession"))?40*1024*1024:16*1024*1024;
            if(incoming==null||pendingId!=id||!op.equals(pendingOp)||incoming.length()+data.length()>max){
                incoming=null;
                js("receive("+id+",'数据过大或传输中断，请分批操作',true)");
                return;
            }
            incoming.append(data);
            if(last){String body=incoming.toString();incoming=null;send(id,op,body);}
        }
        @JavascriptInterface public void send(int id,String op,String json){
            (op.startsWith("update")?updatePool:Arrays.asList("taskMaterialFetch","taskFolderList","taskFolderDownload","taskFolderShare").contains(op)?filePool:pool).execute(()->{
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
        @JavascriptInterface public void archive(boolean export,String password){selectArchive(export,password,0);}
        @JavascriptInterface public void taskArchive(boolean export,String password){selectArchive(export,password,1);}
        @JavascriptInterface public void referenceArchive(boolean export,String password){selectArchive(export,password,2);}
        private void selectArchive(boolean export,String password,int kind){
            runOnUiThread(()->{
                if(secret!=null||isFinishing()||isDestroyed())return;
                secret=password.toCharArray();
                Intent choice=new Intent(export?Intent.ACTION_CREATE_DOCUMENT:Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType(export?"application/octet-stream":"*/*");
                if(export)choice.putExtra(Intent.EXTRA_TITLE,(kind==2?"Shiyi-References-":kind==1?"Shiyi-Tasks-":"Shiyi-Android-")+java.time.LocalDate.now()+".shiyi");
                try{startActivityForResult(choice,kind==2?(export?REFERENCE_EXPORT:REFERENCE_IMPORT):kind==1?(export?TASK_EXPORT:TASK_IMPORT):(export?EXPORT:IMPORT));}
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
            if(request==EXPORT||request==TASK_EXPORT||request==REFERENCE_EXPORT){
                byte[] bytes=request==REFERENCE_EXPORT?references.exportArchive(pass):request==TASK_EXPORT?tasks.exportArchive(pass):engine.exportArchive(pass);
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
                        if(bytes.size()+n>Archive.MAX+52)throw new IOException("文件超过 32 MiB");
                        bytes.write(buf,0,n);
                    }
                    if(request==REFERENCE_IMPORT){
                        ReferenceStore.Preview preview=references.preview(bytes.toByteArray(),pass);
                        runOnUiThread(()->{
                            if(isFinishing()||isDestroyed())return;
                            new AlertDialog.Builder(this).setTitle("恢复 "+preview.count+" 份参考资料？")
                                .setMessage("合并备份与现有资料，保留当前修改和已删除记录，冲突的正文将另存副本。")
                                .setNegativeButton("取消",null).setPositiveButton("恢复",(d,i)->pool.execute(()->{
                                    try{references.restore(preview);js("dispatchEvent(new Event('shiyi-write'))");notice("参考资料已恢复");}
                                    catch(Exception e){failure(e);}
                                })).show();
                        });
                    }else if(request==TASK_IMPORT){
                        TaskStore.Preview preview=tasks.preview(bytes.toByteArray(),pass);
                        runOnUiThread(()->{
                            if(isFinishing()||isDestroyed())return;
                            new AlertDialog.Builder(this).setTitle("恢复 "+preview.count+" 个长任务？")
                                .setMessage("将在本机新建暂停副本，保留现有任务。副本不会自动关联原有记忆。已开启同步时，恢复的副本也会上传。")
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
        if(r==TASK_FOLDER){
            JSONObject pending=pendingTaskFolder;pendingTaskFolder=null;
            if(code!=RESULT_OK||pending==null||data==null||data.getData()==null)return;
            Uri chosen=data.getData();int grants=data.getFlags();
            pool.execute(()->{
                try{
                    safTaskMaterials.retain(chosen,grants);
                    taskFolders.bind(pending.getString("task_id"),pending.getString("stamp"),"saf",chosen.toString());
                    js("dispatchEvent(new Event('shiyi-task-folder'))");
                    notice("已绑定资料目录");
                }catch(Exception e){
                    taskFolders.releaseFailedSelection(chosen.toString());
                    notice("无法绑定目录，请重新打开任务并选择本机专用资料目录");
                }
            });
            return;
        }
        if(r==MATERIAL_EXPORT){
            final MaterialProvider.Item item=pendingMaterial;pendingMaterial=null;
            if(code!=RESULT_OK||item==null||data==null||data.getData()==null)return;
            final Uri uri=data.getData();
            filePool.execute(()->{
                try(InputStream in=new FileInputStream(item.check());OutputStream out=getContentResolver().openOutputStream(uri,"w")){
                    if(out==null)throw new IOException("无法保存资料");
                    byte[] b=new byte[65536];int n;while((n=in.read(b))!=-1)out.write(b,0,n);
                    notice("资料已保存到手机");
                }catch(Exception e){notice("无法保存资料，请重试");}
            });
            return;
        }

        if(r==EXPORT||r==IMPORT||r==TASK_EXPORT||r==TASK_IMPORT||r==REFERENCE_EXPORT||r==REFERENCE_IMPORT){
            if(secret==null){notice("请重新输入密码并选择文件");return;}
            if(code!=RESULT_OK||data==null||data.getData()==null){forget();return;}
            char[] pass=secret;secret=null;
            pool.execute(()->handleFile(r,data.getData(),pass));
            return;
        }
        if(r==3&&code==RESULT_OK)js("scanned("+JSONObject.quote(data.getStringExtra("code"))+")");
    }
    @Override protected void onResume(){
        super.onResume();
        if(web!=null)js("dispatchEvent(new Event('shiyi-resume'));if(window.reloadRows)reloadRows()");
    }
    @Override public void onBackPressed(){
        if(web==null){finish();return;}
        web.evaluateJavascript("window.backPage && backPage()",r->{if(!"true".equals(r))moveTaskToBack(true);});
    }
    @Override public void onDestroy(){
        forget();
        if(engine!=null)engine.destroy();
        pool.shutdownNow();filePool.shutdownNow();updatePool.shutdownNow();MaterialProvider.clear();
        if(web!=null){web.removeJavascriptInterface("Handset");web.destroy();web=null;}
        super.onDestroy();
    }
}
