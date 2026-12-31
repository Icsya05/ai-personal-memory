package app.shiyi.memory;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.LocalDate;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.zip.*;
import org.json.*;

/** Runs on the JVM without Android storage, a device, or an outside service. */
public final class TaskMaterialFolderCheck {
    static final String TASK="T123456789ABC", OTHER="T000000000001", ENTRY="a23456789abcdef0123456789abcdef0";
    static final String VERSION="2026-01-01T00:00:00Z", TREE="content://fixture/tree/primary%3ATest";
    static final TaskMaterialFolders.Check ALLOW=()->{};
    interface Action {void run()throws Exception;}
    static final class Disk implements TaskStore.Disk {
        byte[] bytes;
        public byte[] load(){return bytes==null?null:bytes.clone();}
        public void save(byte[] clear){bytes=clear.clone();}
    }
    static final class Provider implements TaskMaterialFolders.Trees {
        boolean allowed=true,duplicate;
        Runnable onFind=()->{},beforeOpen=()->{};
        TaskMaterialFolders.Document file;
        int releases;
        public boolean granted(String tree){return allowed;}
        public void release(String tree){releases++;}
        public Map<String,List<TaskMaterialFolders.Document>> find(String tree,Set<String> names){
            onFind.run();
            if(file==null||!names.contains("notes.md"))return Collections.emptyMap();
            return Collections.singletonMap("notes.md",duplicate?Arrays.asList(file,file):Collections.singletonList(file));
        }
        void contents(byte[] bytes){
            file=new TaskMaterialFolders.Document(bytes.length,()->{beforeOpen.run();return new ByteArrayInputStream(bytes);});
        }
    }
    static JSONObject obj(Object... args)throws Exception{return Engine.obj(args);}
    static byte[] bytes(String s){return s.getBytes(StandardCharsets.UTF_8);}
    static void require(boolean condition,String label){if(!condition)throw new AssertionError(label);}
    static void denied(String name,Action action)throws Exception{
        try{action.run();}catch(IOException expected){return;}
        throw new AssertionError(name);
    }
    static String stamp(TaskStore tasks)throws Exception{return tasks.run("cloudTaskstamp",obj()).getString("stamp");}
    static JSONObject readArgs(TaskStore tasks,String version)throws Exception{
        return obj("task_id",TASK,"material_id",ENTRY,"expected_stamp",stamp(tasks),"entry_version",version);
    }
    static JSONObject item(String task,String id,String name,String source,String edition)throws Exception{
        return obj("id",id,"task_id",task,"kind","material","title",name,"source",source,"edition",edition,
            "body",TaskMaterialFolders.MARKER,"occurred_on",LocalDate.now().toString(),"updated_at",VERSION);
    }
    static void save(TaskStore tasks,JSONObject row)throws Exception{
        require(tasks.run("taskSave",obj("stamp",stamp(tasks),"item",row)).getBoolean("ok"),"save task row");
    }
    static void bind(TaskStore tasks,TaskMaterialFolders f,String mode,String tree)throws Exception{
        f.bind(TASK,stamp(tasks),mode,tree);
    }
    static JSONObject request(String tool,JSONObject arguments)throws Exception{
        return obj("jsonrpc","2.0","id",1,"method","tools/call","params",obj("name",tool,"arguments",arguments));
    }
    static final class HttpReply {
        final int code;final String text;
        HttpReply(int code,String text){this.code=code;this.text=text;}
    }
    static HttpReply post(JSONObject connection,JSONObject data)throws Exception{
        URL url=new URL("http://127.0.0.1:"+connection.getInt("port")+"/mcp");
        HttpURLConnection http=(HttpURLConnection)url.openConnection(Proxy.NO_PROXY);
        try{
            http.setRequestMethod("POST");http.setDoOutput(true);
            http.setConnectTimeout(2500);http.setReadTimeout(5000);
            http.setRequestProperty("Authorization","Bearer "+connection.getString("token"));
            byte[] payload=bytes(data.toString());http.setFixedLengthStreamingMode(payload.length);
            try(OutputStream body=http.getOutputStream()){body.write(payload);}
            int code=http.getResponseCode();
            String text="";
            if(code==200)try(InputStream stream=http.getInputStream()){
                ByteArrayOutputStream output=new ByteArrayOutputStream();MaterialFiles.copyBounded(stream,output,64*1024);
                text=new String(output.toByteArray(),StandardCharsets.UTF_8);
            }
            return new HttpReply(code,text);
        }finally{http.disconnect();}
    }
    static byte[] word(String text)throws Exception{
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        try(ZipOutputStream zip=new ZipOutputStream(out)){
            zip.putNextEntry(new ZipEntry("word/document.xml"));zip.write(bytes(text));zip.closeEntry();
            zip.putNextEntry(new ZipEntry("other-entry.txt"));zip.write(bytes("never returned"));zip.closeEntry();
        }
        return out.toByteArray();
    }
    public static void main(String[] args)throws Exception{
        Path root=Files.createTempDirectory("shiyi-task-folder-check-");
        try{check(root);}finally{
            try(java.util.stream.Stream<Path> files=Files.walk(root)){
                for(Iterator<Path> i=files.sorted(Comparator.reverseOrder()).iterator();i.hasNext();)Files.deleteIfExists(i.next());
            }
        }
    }
    static void check(Path root)throws Exception{
        Disk taskDisk=new Disk(),folderDisk=new Disk();
        TaskStore tasks=new TaskStore(taskDisk);
        Provider provider=new Provider();
        AtomicInteger fetched=new AtomicInteger();
        byte[] expected=bytes("synthetic download"),same=bytes("do not replace this name");
        String hash=MaterialFiles.hash(expected);
        Runnable[] duringDownload={()->{}};
        MaterialFiles download=new MaterialFiles(root.resolve("cache").toFile(),(url,remaining)->{
            fetched.incrementAndGet();duringDownload[0].run();
            return new MaterialFiles.Reply(200,null,expected.length,"identity",new ByteArrayInputStream(expected),null);
        });
        TaskMaterialFolders folders=new TaskMaterialFolders(tasks,folderDisk,root.resolve("managed").toFile(),provider,download);
        save(tasks,obj("id",TASK,"title","fixture","goal","fixture","status","active","updated_at",VERSION));
        save(tasks,obj("id",OTHER,"title","other","goal","other","status","active","updated_at",VERSION));
        JSONObject row=item(TASK,ENTRY,"notes.md","",""),privateRow=item(OTHER,"b"+ENTRY.substring(1),"other.md","","");
        save(tasks,row);save(tasks,privateRow);
        denied("alias filename",()->save(tasks,item(TASK,"c"+ENTRY.substring(1),"NOTES.MD","","")));
        denied("path traversal",()->save(tasks,item(TASK,"c"+ENTRY.substring(1),"../notes.md","","")));
        denied("URL query rejected",()->save(tasks,item(TASK,"c"+ENTRY.substring(1),"token.md","https://example.com/a?token=fixture","")));
        bind(tasks,folders,"saf",TREE);
        require(folderDisk.load()!=null,"binding saved");
        String large=String.join("",Collections.nCopies(3000,"中"))+"第二段";
        provider.contents(bytes(large));
        JSONObject query=obj("task_id",TASK,"query","notes"),list=folders.list(query,true,ALLOW);
        require(list.getJSONArray("files").length()==1&&list.toString().contains("present")&&!list.toString().contains("content://"),"scope and no URI");
        JSONObject read=readArgs(tasks,VERSION);
        JSONObject first=folders.read(read,ALLOW);
        require(first.getString("excerpt").length()==2800&&first.getString("next_part").equals("1.5"),"bounded first part");
        require(folders.read(new JSONObject(read.toString()).put("part","1.5"),ALLOW).getString("excerpt").endsWith("第二段"),"second part");
        denied("wrong task",()->folders.read(new JSONObject(read.toString()).put("task_id",OTHER),ALLOW));
        denied("stale version",()->folders.read(readArgs(tasks,"old"),ALLOW));
        provider.duplicate=true;
        denied("provider duplicate",()->folders.read(read,ALLOW));
        provider.duplicate=false;

        provider.beforeOpen=()->provider.allowed=false;
        denied("provider revoked during read",()->folders.read(read,ALLOW));
        provider.allowed=true;provider.beforeOpen=()->{};
        provider.onFind=()->{
            try{bind(tasks,folders,"saf",TREE+"-rebound");}catch(Exception e){throw new IllegalStateException(e);}
        };
        denied("folder rebound while listing",()->folders.list(query,true,ALLOW));
        provider.onFind=()->{};
        provider.beforeOpen=()->{
            try{bind(tasks,folders,"managed","");}catch(Exception e){throw new IllegalStateException(e);}
        };
        denied("folder rebound while reading",()->folders.read(read,ALLOW));
        provider.beforeOpen=()->{};
        bind(tasks,folders,"saf",TREE);
        provider.file=new TaskMaterialFolders.Document(-1,()->new ByteArrayInputStream(new byte[TaskMaterialFolders.MAX_READ+1]));
        denied("unknown size streaming limit",()->folders.read(read,ALLOW));
        provider.contents(bytes("do not disclose after stopping MCP"));

        Engine engine=new Engine(root.resolve("memories.json").toFile());
        engine.tasks=tasks;engine.taskFolders=folders;
        try{
            JSONObject connection=engine.start(obj("tasks",false,"write",false));
            HttpReply omitted=post(connection,obj("jsonrpc","2.0","id",1,"method","tools/list"));
            require(!omitted.text.contains("task_files")&&!omitted.text.contains("task_read"),"scope hides tools");
            require(post(connection,request("task_read",read)).text.contains("\"isError\":true"),"ungranted call refused");
            connection=engine.start(obj("tasks",true,"write",false));
            HttpReply exposed=post(connection,obj("jsonrpc","2.0","id",1,"method","tools/list"));
            require(exposed.text.contains("task_open")&&exposed.text.contains("task_milestones")&&
                    exposed.text.contains("task_files")&&exposed.text.contains("task_read")&&!exposed.text.contains("task_create"),
                    "read-only tool discovery and legacy task endpoints");
            require(post(connection,request("task_files",query)).text.contains("notes.md"),"real socket files");
            require(post(connection,request("task_read",read)).text.contains("do not disclose"),"real socket read");
            provider.beforeOpen=()->engine.stop();
            HttpReply revoked=post(connection,request("task_read",read));
            require(revoked.code==401&&!revoked.text.contains("disclose"),"revoked during real MCP transport");
            provider.beforeOpen=()->{};
        }finally{engine.destroy();}

        String before=tasks.run("cloudTasks",obj()).toString();
        require(before.contains(TaskMaterialFolders.MARKER)&&!before.contains("content://")&&!before.contains("do not disclose"),
            "legacy material rows carry metadata only");
        TaskStore legacy=new TaskStore(new Disk());
        require(legacy.run("cloudTaskcommit",obj("stamp",stamp(legacy),"rev",1,"base",obj(),
            "rows",new JSONObject(before).getJSONArray("rows"))).getBoolean("ok"),"existing cloud shape");
        require(legacy.mcp("task_open",obj("task_id",TASK)).getJSONObject("task").getString("id").equals(TASK),"legacy task open");

        bind(tasks,folders,"managed","");
        JSONObject document=item(TASK,"d"+ENTRY.substring(1),"chapter.docx","","");
        save(tasks,document);
        Path managed=root.resolve("managed").resolve(TASK);
        Files.createDirectories(managed);
        Path docx=managed.resolve("chapter.docx");
        String xml="<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"><w:p><w:r><w:t>chapter</w:t></w:r></w:p></w:document>";
        Files.write(docx,word(xml));
        JSONObject docRead=readArgs(tasks,VERSION).put("material_id",document.getString("id"));
        require(folders.read(docRead,ALLOW).getString("excerpt").equals("chapter"),"DOCX bounded XML");
        Files.write(docx,word("<!DOCTYPE a [<!ENTITY exp SYSTEM \"file:///not-a-fixture\">]>"+xml));
        denied("DOCX entity denied",()->folders.read(docRead,ALLOW));
        JSONObject restore=item(TASK,"e"+ENTRY.substring(1),"restore.txt","https://example.com/fixture.txt","sha256:"+hash);
        save(tasks,restore);
        JSONObject fetch=obj("task_id",TASK,"id",restore.getString("id"),"stamp",stamp(tasks),"version",VERSION);
        require(folders.download(fetch).status.equals("downloaded"),"managed no-overwrite publish");
        Path target=managed.resolve("restore.txt");
        require(Arrays.equals(Files.readAllBytes(target),expected),"verified payload");
        require(folders.download(fetch).status.equals("existing")&&fetched.get()==1,"reuse existing");
        Files.write(target,same);
        denied("preserve mismatched existing file",()->folders.download(fetch));
        require(Arrays.equals(Files.readAllBytes(target),same),"old file intact");

        JSONObject competing=item(TASK,"f"+ENTRY.substring(1),"competing.txt","https://example.com/competing.txt","sha256:"+hash);
        save(tasks,competing);
        JSONObject fetchSecond=obj("task_id",TASK,"id",competing.getString("id"),"stamp",stamp(tasks),"version",VERSION);
        duringDownload[0]=()->{try{Files.write(managed.resolve("competing.txt"),same);}catch(IOException e){throw new UncheckedIOException(e);}};
        denied("no replace when name appears during fetch",()->folders.download(fetchSecond));
        require(Arrays.equals(Files.readAllBytes(managed.resolve("competing.txt")),same),"racing file intact");
        duringDownload[0]=()->{};
        bind(tasks,folders,"saf",TREE);
        require(folders.download(fetchSecond).status.equals("manual"),"SAF fallback produces cache only");
        duringDownload[0]=()->{try{bind(tasks,folders,"managed","");}catch(Exception e){throw new IllegalStateException(e);}};
        JSONObject stale=item(TASK,"0"+ENTRY.substring(1),"stale.txt","https://example.com/stale.txt","sha256:"+hash);
        save(tasks,stale);
        denied("rebind during download",()->folders.download(obj("task_id",TASK,"id",stale.getString("id"),
            "stamp",stamp(tasks),"version",VERSION)));
        require(!Files.exists(managed.resolve("stale.txt")),"no stale publish");

        bind(tasks,folders,"saf",TREE);
        tasks.run("taskRemove",obj("stamp",stamp(tasks),"id",TASK));folders.prune();
        require(new JSONObject(new String(folderDisk.load(),StandardCharsets.UTF_8)).length()==0&&provider.releases>0,
            "task deletion prunes device binding");
        System.out.println("PASS Android folder authorization, duplicate names, rebind, byte limits, DOCX, no-overwrite, old task shape and MCP HTTP");
    }
}
