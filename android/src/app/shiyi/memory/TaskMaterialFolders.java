package app.shiyi.memory;

import java.io.*;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;
import javax.xml.parsers.DocumentBuilderFactory;
import org.json.*;
import org.w3c.dom.*;
import org.xml.sax.InputSource;

/** Task file manifests travel with task rows. Folder permissions and bytes do not. */
final class TaskMaterialFolders {
    static final String MARKER="【拾忆资料文件 v1】";
    static final int MAX_READ=8*1024*1024, PAGE=12;
    private static final String CHANGED="资料、任务权限或目录已变更，请重新打开";
    private static final Set<String> EXTENSIONS=new HashSet<>(Arrays.asList(".txt",".md",".docx",".pdf"));
    interface Check {void verify()throws Exception;}
    interface Open {InputStream stream()throws Exception;}
    interface Trees {
        boolean granted(String tree);
        Map<String,List<Document>> find(String tree,Set<String> names)throws Exception;
        void release(String tree);
    }
    static final class Document {
        final long size;
        final Open source; // Null represents a matching, unusable item; it still counts as present.
        Document(long size,Open source){this.size=size;this.source=source;}
    }
    private static final class Binding {
        final String mode,tree,generation;
        Binding(String mode,String tree,String generation){this.mode=mode;this.tree=tree;this.generation=generation;}
    }
    private static final class Selection {
        final JSONObject row;
        final String task,stamp;
        final Binding binding;
        Selection(JSONObject row,String task,String stamp,Binding binding){
            this.row=row;this.task=task;this.stamp=stamp;this.binding=binding;
        }
    }
    private final TaskStore tasks;
    private final TaskStore.Disk disk;
    private final File root;
    private final Trees trees;
    private final MaterialFiles downloads;
    private final Map<String,Binding> bindings=new HashMap<>();

    TaskMaterialFolders(TaskStore tasks,TaskStore.Disk disk,File root,Trees trees,MaterialFiles downloads)throws Exception{
        this.tasks=tasks;this.disk=disk;this.root=root;this.trees=trees;this.downloads=downloads;
        byte[] stored=null;
        try{
            stored=disk.load();
            if(stored!=null){
                JSONObject saved=new JSONObject(new String(stored,StandardCharsets.UTF_8));
                for(Iterator<String> i=saved.keys();i.hasNext();){
                    String task=i.next();JSONObject value=saved.getJSONObject(task);
                    String mode=value.getString("mode"),tree=value.getString("tree");
                    if(task.matches("T[A-F0-9]{12}")&&Arrays.asList("saf","managed").contains(mode))
                        bindings.put(task,new Binding(mode,tree,value.getString("generation")));
                }
            }
        }catch(Exception ignored){
            // A broken local binding cannot authorize access. The owner can bind again without touching task rows.
            bindings.clear();
        }finally{if(stored!=null)Arrays.fill(stored,(byte)0);}
        prune();
    }

    static boolean manifest(JSONObject row){
        return "material".equals(row.optString("kind"))&&MARKER.equals(row.optString("body"));
    }
    static boolean valid(JSONObject row){
        try{validate(row);return true;}catch(IOException e){return false;}
    }
    static void validate(JSONObject row)throws IOException{
        String name=row.optString("title"),suffix=suffix(name);
        if(!name.equals(name.trim())||name.codePointCount(0,name.length())>120||name.startsWith(".")||
           !EXTENSIONS.contains(suffix)||name.matches("(?s).*[<>:\"/\\\\|?*\\x00-\\x1f\\x7f].*")||
           name.split("\\.",2)[0].trim().matches("(?i)CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]"))
            throw new IOException("请登记一个包含扩展名的资料文件名");
        String source=row.optString("source");
        if(!source.isEmpty()){
            okhttp3.HttpUrl url=MaterialFiles.url(source);
            if(url.query()!=null||url.fragment()!=null)throw new IOException("请使用无查询参数的直接 HTTPS 地址");
        }
        MaterialFiles.versionAndHash(row.optString("edition"));
    }
    private static String suffix(String name){
        int dot=name.lastIndexOf('.');
        return dot<0?"":name.substring(dot).toLowerCase(Locale.ROOT);
    }
    private static void keys(JSONObject in,String... fields)throws IOException{
        Set<String> allowed=new HashSet<>(Arrays.asList(fields));
        for(Iterator<String> i=in.keys();i.hasNext();)
            if(!allowed.contains(i.next()))throw new IOException("参数不适用于资料目录");
    }
    private void save(Map<String,Binding> next)throws Exception{
        JSONObject out=new JSONObject();
        for(Map.Entry<String,Binding> entry:next.entrySet()){
            Binding b=entry.getValue();
            out.put(entry.getKey(),Engine.obj("mode",b.mode,"tree",b.tree,"generation",b.generation));
        }
        byte[] clear=out.toString().getBytes(StandardCharsets.UTF_8);
        try{disk.save(clear);}finally{Arrays.fill(clear,(byte)0);}
    }
    private void releaseUnused(Collection<Binding> old){
        for(Binding binding:old)if(binding.mode.equals("saf")&&
                bindings.values().stream().noneMatch(b->b.tree.equals(binding.tree)))trees.release(binding.tree);
    }
    void bind(String task,String expectedStamp,String mode,String tree)throws Exception{
        if(!Arrays.asList("","saf","managed").contains(mode)||(mode.equals("saf")?tree.isEmpty():!tree.isEmpty()))
            throw new IOException("目录绑定类型无效");
        synchronized(tasks){
            tasks.materialState(task,false,expectedStamp);
            synchronized(this){
                if("saf".equals(mode)&&!trees.granted(tree))throw new IOException("系统目录读取授权不可用");
                Binding old=bindings.get(task);
                Map<String,Binding> next=new HashMap<>(bindings);
                if(mode.isEmpty())next.remove(task);
                else next.put(task,new Binding(mode,tree,UUID.randomUUID().toString()));
                save(next);
                bindings.clear();bindings.putAll(next);
                if(old!=null)releaseUnused(Collections.singleton(old));
            }
        }
    }
    void prune()throws Exception{
        synchronized(tasks){
            Set<String> live=tasks.materialTaskIds();
            synchronized(this){
                List<Binding> removed=new ArrayList<>();
                for(Iterator<Map.Entry<String,Binding>> i=bindings.entrySet().iterator();i.hasNext();){
                    Map.Entry<String,Binding> e=i.next();
                    if(!live.contains(e.getKey())){removed.add(e.getValue());i.remove();}
                }
                if(!removed.isEmpty())try{save(bindings);}finally{releaseUnused(removed);}
            }
        }
    }
    synchronized void releaseFailedSelection(String tree){
        releaseUnused(Collections.singleton(new Binding("saf",tree,"")));
    }
    private synchronized Binding current(String id){return bindings.get(id);}

    private File managed(String task)throws IOException{
        // Only app-private files and validated task IDs reach this path.
        if(!task.matches("T[A-F0-9]{12}"))throw new IOException(CHANGED);
        return MaterialFiles.directory(new File(MaterialFiles.directory(root),task));
    }
    private Map<String,List<Document>> probe(String task,Binding binding,Set<String> names)throws Exception{
        if(binding.mode.equals("saf")){
            if(!trees.granted(binding.tree))throw new IOException("系统目录读取授权不可用");
            return trees.find(binding.tree,names);
        }
        Map<String,List<Document>> found=new HashMap<>();
        File folder=managed(task);
        for(String name:names){
            Path path=new File(folder,name).toPath();
            if(!Files.exists(path,LinkOption.NOFOLLOW_LINKS))continue;
            if(!Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS)||Files.isSymbolicLink(path))
                found.put(name,Collections.singletonList(new Document(-1,null)));
            else found.put(name,Collections.singletonList(new Document(Files.size(path),
                ()->Files.newInputStream(path,StandardOpenOption.READ,LinkOption.NOFOLLOW_LINKS))));
        }
        return found;
    }
    private static Document unique(Map<String,List<Document>> found,String name)throws IOException{
        List<Document> matches=found.get(name);
        if(matches==null||matches.isEmpty())return null;
        if(matches.size()!=1||matches.get(0).source==null)
            throw new IOException("目录中存在同名或不可访问的项目，请先核对文件");
        return matches.get(0);
    }
    private static List<JSONObject> manifestRows(JSONObject state)throws JSONException{
        JSONArray rows=state.getJSONArray("files");
        List<JSONObject> files=new ArrayList<>();
        for(int i=0;i<rows.length();i++)files.add(rows.getJSONObject(i));
        return files;
    }
    JSONObject list(JSONObject in,boolean ai,Check auth)throws Exception{
        keys(in,"task_id","query","offset");
        String task=Engine.text(in,"task_id",13),query=in.optString("query","").toLowerCase(Locale.ROOT).trim();
        Object raw=in.opt("offset");int offset=raw==null?0:in.getInt("offset");
        if(offset<0||offset>100000||(raw!=null&&!(raw instanceof Integer))||query.length()>120||
            (in.has("query")&&!(in.opt("query") instanceof String)))throw new IOException("文件名查询或页码无效");
        auth.verify();
        JSONObject state=tasks.materialState(task,ai,null);
        Binding binding=current(task);
        List<JSONObject> all=manifestRows(state);
        List<JSONObject> filtered=new ArrayList<>();
        Set<String> names=new HashSet<>();Map<String,Integer> counts=new HashMap<>();
        for(JSONObject row:all){
            String name=row.getString("title");
            counts.merge(name.toLowerCase(Locale.ROOT),1,Integer::sum);
            if(name.toLowerCase(Locale.ROOT).contains(query))filtered.add(row);
        }
        List<JSONObject> page=filtered.subList(Math.min(offset,filtered.size()),Math.min(offset+PAGE,filtered.size()));
        for(JSONObject row:page)names.add(row.getString("title"));
        Map<String,List<Document>> found=Collections.emptyMap();
        boolean available=false;
        if(binding!=null)try{
            found=probe(task,binding,names);available=true;
        }catch(Exception ignored){}
        JSONArray result=new JSONArray();
        for(JSONObject row:page){
            String name=row.getString("title"),status="missing";
            if(counts.get(name.toLowerCase(Locale.ROOT))>1)status="duplicate";
            else if(!available)status=binding==null?"unbound":"unavailable";
            else try{
                Document doc=unique(found,name);
                if(doc!=null)status=doc.size>MAX_READ?"too_large":"present";
            }catch(IOException e){status="duplicate_or_unavailable";}
            result.put(Engine.obj("id",row.getString("id"),"title",name,"version",row.getString("updated_at"),
                "source",row.optString("source"),"edition",row.optString("edition"),
                "occurred_on",row.optString("occurred_on"),"valid_until",row.optString("valid_until"),
                "local_status",status,"reader_supported",!name.toLowerCase(Locale.ROOT).endsWith(".pdf")));
        }
        synchronized(tasks){
            JSONObject last=tasks.materialState(task,ai,state.getString("stamp"));
            if(!last.toString().equals(state.toString())||current(task)!=binding||
               (available&&binding.mode.equals("saf")&&!trees.granted(binding.tree)))throw new IOException(CHANGED);
        }
        auth.verify();
        return Engine.obj("stamp",state.getString("stamp"),"files",result,
            "next_offset",offset+PAGE<filtered.size()?offset+PAGE:JSONObject.NULL,
            "folder",binding==null?"unbound":binding.mode,"folder_available",available);
    }
    private Selection select(String task,String id,String stamp,String version,boolean ai)throws Exception{
        if(!id.matches("[0-9a-f]{32}"))throw new IOException(CHANGED);
        List<JSONObject> files=manifestRows(tasks.materialState(task,ai,stamp));
        JSONObject found=null;int matches=0;
        for(JSONObject row:files)if(id.equals(row.getString("id")))found=row;
        if(found==null||!version.equals(found.getString("updated_at")))throw new IOException(CHANGED);
        for(JSONObject row:files)if(row.getString("title").equalsIgnoreCase(found.getString("title")))matches++;
        if(matches!=1)throw new IOException("请先解决任务资料清单中的同名登记");
        Binding binding=current(task);
        if(binding==null)throw new IOException("请先绑定此任务的资料目录");
        return new Selection(found,task,stamp,binding);
    }
    private void verify(Selection before,boolean ai)throws Exception{
        Selection now=select(before.task,before.row.getString("id"),before.stamp,before.row.getString("updated_at"),ai);
        if(now.binding!=before.binding||!now.row.toString().equals(before.row.toString())||
           (now.binding.mode.equals("saf")&&!trees.granted(now.binding.tree)))throw new IOException(CHANGED);
    }
    private static byte[] bounded(InputStream in,int maximum)throws IOException{
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        byte[] b=new byte[32768];int n;
        while((n=in.read(b))!=-1){
            if(Thread.currentThread().isInterrupted()||out.size()>maximum-n)throw new IOException("本机资料超过读取上限");
            out.write(b,0,n);
        }
        return out.toByteArray();
    }
    private static String utf8(byte[] bytes)throws CharacterCodingException{
        String text=StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
        return text.startsWith("\uFEFF")?text.substring(1):text;
    }
    private String docx(byte[] raw)throws Exception{
        File tmp=File.createTempFile(".shiyi-docx-",".tmp",MaterialFiles.directory(root));
        try{
            Files.write(tmp.toPath(),raw);
            try(ZipFile zip=new ZipFile(tmp)){
                if(zip.size()>1000)throw new IOException("DOCX 内容过多");
                ZipEntry document=null;
                for(Enumeration<? extends ZipEntry> iter=zip.entries();iter.hasMoreElements();){
                    ZipEntry entry=iter.nextElement();
                    if(entry.getName().equals("word/document.xml")){
                        if(document!=null||entry.isDirectory())throw new IOException("DOCX 正文无效");
                        document=entry;
                    }
                }
                if(document==null||document.getSize()<0||document.getSize()>4*1024*1024)
                    throw new IOException("DOCX 正文超过读取上限或不可用");
                String xml;
                try(InputStream in=zip.getInputStream(document)){xml=utf8(bounded(in,4*1024*1024));}
                if(xml.contains("<!DOCTYPE")||xml.contains("<!ENTITY"))throw new IOException("DOCX 正文包含不支持的声明");
                DocumentBuilderFactory factory=DocumentBuilderFactory.newInstance();
                factory.setNamespaceAware(true);
                javax.xml.parsers.DocumentBuilder parser=factory.newDocumentBuilder();
                parser.setEntityResolver((publicId,systemId)->{throw new org.xml.sax.SAXException("External XML is not allowed");});
                String namespace="http://schemas.openxmlformats.org/wordprocessingml/2006/main";
                NodeList parts=parser.parse(new InputSource(new StringReader(xml))).getElementsByTagNameNS(namespace,"p");
                StringBuilder text=new StringBuilder();
                for(int i=0;i<parts.getLength();i++){
                    NodeList words=((Element)parts.item(i)).getElementsByTagNameNS(namespace,"t");
                    for(int j=0;j<words.getLength();j++)text.append(words.item(j).getTextContent());
                    text.append('\n');
                    if(text.length()>1_500_000)throw new IOException("DOCX 正文过长，请按章节拆分");
                }
                return text.toString().trim();
            }
        }finally{Files.deleteIfExists(tmp.toPath());}
    }
    JSONObject read(JSONObject in,Check auth)throws Exception{
        keys(in,"task_id","material_id","entry_version","expected_stamp","part");
        auth.verify();
        Selection selected=select(Engine.text(in,"task_id",13),Engine.text(in,"material_id",32),
            Engine.text(in,"expected_stamp",64),Engine.text(in,"entry_version",64),true);
        String part=in.optString("part","1.1"),name=selected.row.getString("title");
        if(!part.matches("1\\.[1-9][0-9]{0,3}"))throw new IOException("文本资料请使用 1.1 或返回的下一段编号");
        if(suffix(name).equals(".pdf"))throw new IOException("Android 暂不提取 PDF 正文，请在阅读器查看");
        Document doc=unique(probe(selected.task,selected.binding,Collections.singleton(name)),name);
        if(doc==null||doc.size>MAX_READ)throw new IOException("本机资料缺失或超过 8 MiB");
        byte[] raw;
        try(InputStream file=doc.source.stream()){raw=bounded(file,MAX_READ);}
        if(doc.size>=0&&raw.length!=doc.size)throw new IOException(CHANGED);
        String hash=MaterialFiles.hash(raw),expected=MaterialFiles.versionAndHash(selected.row.optString("edition"))[1];
        if(!expected.isEmpty()&&!hash.equals(expected))throw new IOException("文件 SHA-256 与清单不匹配");
        String text=suffix(name).equals(".docx")?docx(raw):utf8(raw);
        if(text.indexOf('\0')>=0||text.length()>1_500_000)throw new IOException("文件正文不受支持或过长");
        int section=Integer.parseInt(part.substring(2));
        // Page offsets count Unicode code points, so a page never splits a surrogate pair.
        int start=(section-1)*700,length=text.codePointCount(0,text.length());
        if(start>=Math.max(1,length))throw new IOException("资料段落不存在");
        String excerpt=text.substring(text.offsetByCodePoints(0,start),
            text.offsetByCodePoints(0,Math.min(length,start+2800)));
        synchronized(tasks){verify(selected,true);}
        auth.verify();
        return Engine.obj("id",selected.row.getString("id"),"title",name,"version",selected.row.getString("updated_at"),
            "source",selected.row.optString("source"),"part",part,"excerpt",excerpt,"sha256",hash,
            "next_part",start+2800<length?"1."+(section+4):JSONObject.NULL);
    }

    static final class Restored {
        final MaterialFiles.Result cache;
        final String status;
        private final Selection selection;
        Restored(String status,MaterialFiles.Result cache,Selection selection){
            this.status=status;this.cache=cache;this.selection=selection;
        }
    }
    void checkRestore(Restored restored)throws Exception{
        synchronized(tasks){verify(restored.selection,false);}
    }
    Restored download(JSONObject in)throws Exception{
        keys(in,"task_id","id","version","stamp");
        Selection selected=select(Engine.text(in,"task_id",13),Engine.text(in,"id",32),
            Engine.text(in,"stamp",64),Engine.text(in,"version",64),false);
        String name=selected.row.getString("title"),edition=selected.row.optString("edition"),source=selected.row.optString("source");
        String expected=MaterialFiles.versionAndHash(edition)[1];
        Document existing=unique(probe(selected.task,selected.binding,Collections.singleton(name)),name);
        if(existing!=null){
            if(!expected.isEmpty()){
                if(existing.size>MaterialFiles.MAX_FILE)throw new IOException("已有文件超过校验上限");
                String actual;
                try(InputStream inFile=existing.source.stream()){actual=MaterialFiles.streamHash(inFile,MaterialFiles.MAX_FILE);}
                if(!actual.equals(expected))throw new IOException("已有同名文件校验不符，原件保留");
            }
            synchronized(tasks){verify(selected,false);}
            return new Restored("existing",null,selected);
        }
        if(downloads==null||source.isEmpty())throw new IOException("没有可用的下载链接或下载组件");
        MaterialFiles.Result cache=downloads.download(source,edition,name);
        if(!selected.binding.mode.equals("managed")){
            synchronized(tasks){verify(selected,false);}
            return new Restored("manual",cache,selected);
        }
        File folder=managed(selected.task),target=new File(folder,name);
        File stage=File.createTempFile(".shiyi-material-",".tmp",folder);
        try{
            try(InputStream file=new FileInputStream(cache.file);FileOutputStream out=new FileOutputStream(stage)){
                MaterialFiles.copyBounded(file,out,MaterialFiles.MAX_FILE);
                out.getFD().sync();
            }
            if(!MaterialFiles.fileHash(stage).equals(cache.hash))throw new IOException("本机校验失败");
            synchronized(tasks){
                verify(selected,false);
                // A no-replace link publishes only after verification and cannot truncate an existing file.
                Files.createLink(target.toPath(),stage.toPath());
            }
        }finally{Files.deleteIfExists(stage.toPath());}
        return new Restored("downloaded",null,selected);
    }
}
