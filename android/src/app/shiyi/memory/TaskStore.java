package app.shiyi.memory;

import java.io.IOException;
import java.util.*;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import org.json.*;

/** The local edit and cloud commit both compare the stamp before replacing a file. */
final class TaskStore {
    interface Disk { byte[] load() throws Exception; void save(byte[] bytes) throws Exception; }
    private final Disk disk;
    TaskStore(Disk disk){this.disk=disk;}
    private JSONObject read() throws Exception {
        byte[] bytes=disk.load();
        if(bytes==null)return Engine.obj("stamp","initial","base",new JSONObject(),"rev",0,"rows",new JSONArray());
        JSONObject current=new JSONObject(new String(bytes,StandardCharsets.UTF_8));
        current.getJSONArray("rows");
        current.getJSONObject("base");
        current.getString("stamp");
        return current;
    }
    synchronized byte[] exportArchive(char[] password)throws Exception{
        JSONArray rows=read().getJSONArray("rows");
        if(rows.length()==0)throw new IOException("还没有长任务");
        byte[] clear=Engine.obj("taskArchive",1,"rows",rows).toString().getBytes(StandardCharsets.UTF_8);
        try{return Archive.pack(clear,password);}finally{Arrays.fill(clear,(byte)0);}
    }
    static final class Preview{
        final String stamp;
        final JSONArray rows;
        final int count;
        Preview(String stamp,JSONArray rows,int count){this.stamp=stamp;this.rows=rows;this.count=count;}
    }
    static String uuid(){return UUID.randomUUID().toString().replace("-","");}
    synchronized Preview preview(byte[] archive,char[] password)throws Exception{
        byte[] clear=Archive.unpack(archive,password);
        JSONObject data;
        try{data=new JSONObject(new String(clear,StandardCharsets.UTF_8));}
        finally{Arrays.fill(clear,(byte)0);}
        if(data.optInt("taskArchive")!=1)throw new IOException("请选择手机长任务备份");
        JSONArray rows=data.getJSONArray("rows");
        Map<String,String> ids=new HashMap<>();
        Set<String> seen=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String id=row.getString("id"),title=row.getString("title");
            if(!seen.add(id)||title.trim().isEmpty()||!row.has("updated_at"))
                throw new IOException("任务备份格式有误");
            if(!row.has("task_id")){
                if(!id.matches("T[A-F0-9]{12}")||row.getString("goal").trim().isEmpty())throw new IOException("任务信息无效");
                ids.put(id,"T"+uuid().substring(0,12).toUpperCase(Locale.ROOT));
            }
        }
        if(ids.isEmpty())throw new IOException("没有可恢复的长任务");
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(row.has("task_id")){
                String parent=ids.get(row.getString("task_id"));
                if(parent==null||!row.getString("kind").matches("material|attempt|progress|milestone")||
                    row.getString("body").trim().isEmpty())throw new IOException("任务记录无效");
                row.put("task_id",parent).put("id",uuid());
            }else{
                String title=row.getString("title");
                int end=title.offsetByCodePoints(0,Math.min(90,title.codePointCount(0,title.length())));
                row.put("id",ids.get(row.getString("id"))).put("status","paused")
                    .put("title","恢复 · "+title.substring(0,end));
            }
        }
        return new Preview(read().getString("stamp"),rows,ids.size());
    }
    synchronized void restore(Preview preview)throws Exception{
        JSONObject current=read();
        if(!preview.stamp.equals(current.getString("stamp")))throw new IOException("任务库已改变，请重新预览");
        JSONArray rows=current.getJSONArray("rows");
        for(int i=0;i<preview.rows.length();i++)rows.put(preview.rows.getJSONObject(i));
        write(current);
    }
    synchronized void checkHandoff(JSONObject input,LocalDate day)throws Exception{
        JSONObject current=read();
        String task=input.getString("taskId");
        String changed="任务记录已变化或过期，请重新打开后预览。";
        if(!current.getString("stamp").equals(input.getString("stamp")))throw new IOException(changed);
        JSONArray rows=current.getJSONArray("rows");
        JSONObject header=handoffRow(rows,task);
        if(header==null||!header.has("status"))throw new IOException(changed);
        JSONObject entry=handoffEntry(rows,input.getString("entryId"),task,day,changed);
        if(!input.isNull("pageIndex")){
            if(!"material".equals(entry.optString("kind"))||!(input.opt("pageIndex") instanceof Integer))
                throw new IOException(changed);
            int page=input.getInt("pageIndex");
            String[] pages=entry.optString("body").split("\f",-1);
            if(page<0||page>=pages.length||pages[page].trim().isEmpty())throw new IOException(changed);
        }
        String progress=input.optString("progressId"),repeat=input.optString("repeatId");
        if(!progress.isEmpty()&&!"progress".equals(handoffEntry(rows,progress,task,day,changed).optString("kind")))
            throw new IOException(changed);
        if(!repeat.isEmpty()){
            JSONObject check=handoffEntry(rows,repeat,task,day,changed);
            if(!"attempt".equals(entry.optString("kind"))||!"attempt".equals(check.optString("kind"))||
                !"独立完成".equals(check.optString("stage"))||!check.optString("gap").trim().isEmpty()||
                check.getString("occurred_on").compareTo(entry.getString("occurred_on"))<=0||
                !handoffMode(entry).matches("(?:(?:明确)?(?:限时|不限时) *)?(?:口述(?:作答)?|口试|书面(?:作答)?|笔试)")||
                !handoffMode(entry).equals(handoffMode(check))||
                entry.optString("knowledge").trim().isEmpty()||!entry.optString("knowledge").trim().equals(check.optString("knowledge").trim()))
                throw new IOException(changed);
        }
    }
    private static String handoffMode(JSONObject row){
        return row.optString("ability").replaceAll("[\\s\\p{Zs}\\u2028\\u2029\\uFEFF]+"," ").trim();
    }
    private static JSONObject handoffRow(JSONArray rows,String id){
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.optJSONObject(i);
            if(row!=null&&id.equals(row.optString("id")))return row;
        }
        return null;
    }
    private static JSONObject handoffEntry(JSONArray rows,String id,String task,LocalDate day,String changed)throws IOException{
        JSONObject row=handoffRow(rows,id);
        if(row==null||!task.equals(row.optString("task_id"))||"archive".equals(row.optString("review")))
            throw new IOException(changed);
        try{
            String expires=row.optString("valid_until");
            if(LocalDate.parse(row.optString("occurred_on")).isAfter(day)||
                (!expires.isEmpty()&&LocalDate.parse(expires).isBefore(day)))throw new IOException(changed);
        }catch(DateTimeParseException error){throw new IOException(changed);}
        return row;
    }
    synchronized JSONObject materialReference(JSONObject in)throws Exception{
        if(in.length()!=4||!in.has("task_id")||!in.has("id")||!in.has("stamp")||!in.has("updated_at"))throw new IOException("请选择已保存的任务资料");
        JSONObject current=read();
        if(!current.getString("stamp").equals(in.getString("stamp")))throw new IOException("任务已变更，请刷新后操作");
        String parent=in.getString("task_id"),id=in.getString("id"),version=in.getString("updated_at");
        if(!parent.matches("T[A-F0-9]{12}")||!id.matches("[0-9a-f]{32}"))throw new IOException("任务编号无效");
        boolean header=false;JSONObject found=null;JSONArray rows=current.getJSONArray("rows");
        for(int i=0;i<rows.length();i++){
            JSONObject r=rows.getJSONObject(i);
            if(parent.equals(r.optString("id"))&&r.has("status"))header=true;
            if(id.equals(r.optString("id"))&&parent.equals(r.optString("task_id"))&&"material".equals(r.optString("kind"))&&version.equals(r.optString("updated_at")))found=r;
        }
        if(!header||found==null)throw new IOException("资料已变更，请刷新后操作");
        return new JSONObject(found.toString());
    }
    synchronized JSONObject run(String op,JSONObject in)throws Exception{
        JSONObject current=read();
        if(op.equals("cloudTasks"))return current;
        if(op.equals("cloudTaskstamp"))return Engine.obj("stamp",current.getString("stamp"));
        if(!current.getString("stamp").equals(in.getString("stamp")))return Engine.obj("ok",false);
        if(op.equals("cloudTaskcommit")){
            if(in.getLong("rev")<current.getLong("rev"))throw new IOException("长任务版本已变化");
            current.put("rows",in.getJSONArray("rows")).put("base",in.getJSONObject("base")).put("rev",in.getLong("rev"));
        }else if(op.equals("taskRemove")){
            JSONArray rows=current.getJSONArray("rows"),keep=new JSONArray();
            String id=in.getString("id");
            if(!id.matches("T[A-F0-9]{12}|[0-9a-f]{32}"))throw new IOException("编号无效");
            for(int i=0;i<rows.length();i++){
                JSONObject item=rows.getJSONObject(i);
                if(!id.equals(item.getString("id"))&&!id.equals(item.optString("task_id")))keep.put(item);
            }
            current.put("rows",keep);
        }else if(op.equals("taskSave")){
            JSONObject item=in.getJSONObject("item");
            JSONArray all=current.getJSONArray("rows");
            String id=item.getString("id"),parent=item.optString("task_id");
            boolean allowed=parent.isEmpty();
            int at=-1;
            for(int i=0;i<all.length();i++){
                JSONObject old=all.getJSONObject(i);
                if(old.getString("id").equals(parent)&&old.optString("status").equals("active"))allowed=true;
                if(old.getString("id").equals(id)){
                    if(!old.optString("task_id").equals(parent)||!old.optString("kind").equals(item.optString("kind")))
                        throw new IOException("任务条目已变更");
                    at=i;
                }
            }
            if(!allowed)throw new IOException("任务已暂停、完成或移除");
            if(at<0)all.put(item);else all.put(at,item);
        }else throw new IOException("无效操作");
        return write(current);
    }
    private JSONObject write(JSONObject current)throws Exception{
        String stamp=UUID.randomUUID().toString();
        current.put("stamp",stamp);
        byte[] data=current.toString().getBytes(StandardCharsets.UTF_8);
        if(data.length>12*1024*1024)throw new IOException("任务文件过大，原数据保留");
        disk.save(data);
        return Engine.obj("ok",true,"stamp",stamp);
    }
}
