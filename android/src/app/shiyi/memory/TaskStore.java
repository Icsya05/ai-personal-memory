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
        boolean linked=false;
        for(int i=0;i<rows.length();i++)if("link".equals(rows.getJSONObject(i).optString("kind")))linked=true;
        byte[] clear=Engine.obj("taskArchive",linked?2:1,"rows",rows).toString().getBytes(StandardCharsets.UTF_8);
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
        if(data.optInt("taskArchive")!=1&&data.optInt("taskArchive")!=2)throw new IOException("请选择手机长任务备份");
        JSONArray rows=data.getJSONArray("rows");
        Map<String,String> ids=new HashMap<>(),entryIds=new HashMap<>();
        Set<String> seen=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String id=row.getString("id");
            if("link".equals(row.optString("kind"))){
                if(data.optInt("taskArchive")!=2||!seen.add(id))throw new IOException("关联重复或备份版本无效");
                validateLink(row);
                continue;
            }
            String title=row.getString("title");
            if(!seen.add(id)||title.trim().isEmpty()||!row.has("updated_at"))
                throw new IOException("任务备份格式有误");
            if(!row.has("task_id")){
                if(!id.matches("T[A-F0-9]{12}")||row.getString("goal").trim().isEmpty())throw new IOException("任务信息无效");
                ids.put(id,"T"+uuid().substring(0,12).toUpperCase(Locale.ROOT));
            }
        }
        if(ids.isEmpty())throw new IOException("没有可恢复的长任务");
        validateLinks(rows);
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(row.has("task_id")){
                String parent=ids.get(row.getString("task_id"));
                if("link".equals(row.getString("kind"))){
                    // The archive always restores a new paused task, never the original.
                    if(parent==null)throw new IOException("关联缺少任务");
                    // A copy must never inherit an association without confirmation.
                    continue;
                }
                if(parent==null||!row.getString("kind").matches("material|attempt|progress|milestone")||
                    row.getString("body").trim().isEmpty())throw new IOException("任务记录无效");
                String newId=uuid();entryIds.put(row.getString("id"),newId);
                row.put("task_id",parent).put("id",newId);
            }else{
                String title=row.getString("title");
                int end=title.offsetByCodePoints(0,Math.min(90,title.codePointCount(0,title.length())));
                row.put("id",ids.get(row.getString("id"))).put("status","paused")
                    .put("title","恢复 · "+title.substring(0,end));
            }
        }
        JSONArray copies=new JSONArray();
        for(int i=0;i<rows.length();i++){
            JSONObject r=rows.getJSONObject(i);
            if("link".equals(r.optString("kind")))continue;
            String parent="milestone".equals(r.optString("kind"))?stageParent(r.optString("body")):"";
            if(!parent.isEmpty()){
                String mapped=entryIds.get(parent);
                if(mapped==null)throw new IOException("小进度缺少所属阶段");
                r.put("body",r.getString("body").replace("【所属阶段："+parent+"】","【所属阶段："+mapped+"】"));
            }
            copies.put(r);
        }
        return new Preview(read().getString("stamp"),copies,ids.size());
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
    synchronized Set<String> materialTaskIds()throws Exception{
        Set<String> ids=new HashSet<>();
        JSONArray rows=read().getJSONArray("rows");
        for(int i=0;i<rows.length();i++){
            JSONObject current=rows.getJSONObject(i);
            if(!current.has("task_id")&&current.has("status"))ids.add(current.getString("id"));
        }
        return ids;
    }
    synchronized JSONObject materialState(String task,boolean ai,String expectedStamp)throws Exception{
        JSONObject state=read();String stamp=state.getString("stamp");
        if(!task.matches("T[A-F0-9]{12}")||(expectedStamp!=null&&!stamp.equals(expectedStamp)))
            throw new IOException("任务已变更，请重新打开");
        JSONArray rows=state.getJSONArray("rows");
        JSONObject header=ai?aiHeader(rows,task):handoffRow(rows,task);
        if(header==null||header.has("task_id")||!header.has("status"))throw new IOException("任务已移除");
        List<JSONObject> files=new ArrayList<>();
        LocalDate day=LocalDate.now();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(!task.equals(row.optString("task_id"))||!TaskMaterialFolders.manifest(row)||!TaskMaterialFolders.valid(row)||
               !row.optString("id").matches("[0-9a-f]{32}")||row.optString("updated_at").isEmpty()||(ai&&!aiSafe(row)))continue;
            try{
                LocalDate start=LocalDate.parse(row.optString("occurred_on"));
                String until=row.optString("valid_until");
                if(start.isAfter(day)||(!until.isEmpty()&&LocalDate.parse(until).isBefore(day)))continue;
            }catch(DateTimeParseException error){continue;}
            files.add(row);
        }
        files.sort(Comparator.comparing((JSONObject r)->r.optString("title")).thenComparing(r->r.optString("id")));
        return Engine.obj("stamp",stamp,"files",new JSONArray(files));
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
    private static void validateLink(JSONObject row)throws Exception{
        aiKeys(row,"id","task_id","kind","ref_id","occurred_on","updated_at");
        if(!row.getString("id").matches("L[0-9a-f]{32}")||!"link".equals(row.getString("kind"))||
           !row.getString("ref_id").matches("[0-9a-f]{32}")||!row.getString("task_id").matches("T[0-9A-F]{12}"))
            throw new IOException("任务关联格式无效");
        LocalDate.parse(row.getString("occurred_on"));
        java.time.Instant.parse(row.getString("updated_at"));
    }
    private static void validateLinks(JSONArray rows)throws Exception{
        Set<String> headers=new HashSet<>(),pairs=new HashSet<>(),ids=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String id=row.getString("id");
            if(!ids.add(id))throw new IOException("重复的任务编号");
            if(row.has("status")&&!row.has("task_id"))headers.add(id);
        }
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(!"link".equals(row.optString("kind"))&&!row.getString("id").startsWith("L"))continue;
            validateLink(row);
            String task=row.getString("task_id");
            if(!headers.contains(task)||!pairs.add(task+"/"+row.getString("ref_id")))throw new IOException("重复或失效的关联");
        }
    }
    synchronized Set<String> activeLinkedMemoryIds()throws Exception{
        JSONArray rows=read().getJSONArray("rows");
        Set<String> open=new HashSet<>(),linked=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(!row.has("task_id")&&row.has("status")&&!"done".equals(row.getString("status")))
                open.add(row.getString("id"));
        }
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if("link".equals(row.optString("kind"))&&open.contains(row.optString("task_id")))
                linked.add(row.getString("ref_id"));
        }
        return linked;
    }
    synchronized Set<String> linkedIds(String task)throws Exception{
        JSONArray rows=read().getJSONArray("rows");
        aiHeader(rows,task);
        Set<String> ids=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if("link".equals(row.optString("kind"))&&task.equals(row.optString("task_id")))ids.add(row.getString("ref_id"));
        }
        return ids;
    }
    synchronized JSONObject attach(JSONObject in,boolean ai)throws Exception{
        JSONObject current=read();
        String task=in.getString("task_id"),memory=in.getString("ref_id");
        JSONArray rows=current.getJSONArray("rows");
        JSONObject header=ai?aiHeader(rows,task):handoffRow(rows,task);
        if(header==null||!"active".equals(header.optString("status")))throw new IOException("任务不可用");
        if(!current.getString("stamp").equals(in.getString("expected_stamp")))throw new IOException("请刷新任务后重试");
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(task.equals(row.optString("task_id"))&&memory.equals(row.optString("ref_id")))
                return Engine.obj("ok",true,"created",false,"stamp",current.getString("stamp"));
        }
        JSONObject link=Engine.obj("id","L"+uuid(),"kind","link","task_id",task,"ref_id",memory,
            "occurred_on",LocalDate.now().toString(),"updated_at",java.time.Instant.now().toString());
        validateLink(link);
        rows.put(link);
        return write(current).put("created",true);
    }
    private static JSONArray filtered(JSONObject current,boolean links)throws Exception{
        JSONArray rows=current.getJSONArray("rows"),out=new JSONArray();
        for(int i=0;i<rows.length();i++){
            JSONObject r=rows.getJSONObject(i);
            if(links=="link".equals(r.optString("kind")))out.put(r);
        }
        return out;
    }
    private static JSONArray array(JSONObject obj,String key)throws Exception{
        if(!obj.has(key))obj.put(key,new JSONArray());
        return obj.getJSONArray(key);
    }
    private static JSONArray edges(JSONObject current)throws Exception{
        JSONArray rows=filtered(current,true),pending=array(current,"pending"),removed=array(current,"unlinks");
        for(int i=0;i<pending.length();i++)rows.put(pending.getJSONObject(i));
        for(int i=0;i<removed.length();i++)rows.put(Engine.obj("id",removed.getString(i),"deleted",true));
        return rows;
    }
    private static void combine(JSONObject current,JSONArray tasks,JSONArray links)throws Exception{
        JSONArray removed=new JSONArray(),pending=new JSONArray(),retired=array(current,"retired");
        Set<String> headers=new HashSet<>(),dead=new HashSet<>(),ids=new HashSet<>(),pairs=new HashSet<>();
        for(int i=0;i<retired.length();i++)dead.add(retired.getString(i));
        for(int i=0;i<tasks.length();i++){
            JSONObject t=tasks.getJSONObject(i);
            if(t.has("ref_id")||"link".equals(t.optString("kind"))||t.getString("id").startsWith("L"))
                throw new IOException("任务快照不能包含关联");
            if(t.has("status"))headers.add(t.getString("id"));
        }
        Map<String,JSONObject> prior=new HashMap<>();
        JSONArray old=edges(current);
        for(int i=0;i<old.length();i++)prior.put(old.getJSONObject(i).getString("id"),old.getJSONObject(i));
        for(int i=0;i<links.length();i++){
            JSONObject r=links.getJSONObject(i);
            String id=r.getString("id");
            if(!id.matches("L[0-9a-f]{32}")||!ids.add(id))throw new IOException("关联编号无效");
            JSONObject before=prior.remove(id);
            if(Boolean.TRUE.equals(r.opt("deleted"))&&r.length()==2){removed.put(id);continue;}
            validateLink(r);
            if(before!=null)for(String key:new String[]{"task_id","ref_id","occurred_on","updated_at"})
                if(!r.getString(key).equals(before.optString(key)))throw new IOException("关联不可修改");
            String task=r.getString("task_id");
            if(!pairs.add(task+"/"+r.getString("ref_id")))throw new IOException("重复关联");
            if(dead.contains(task))removed.put(id);
            else if(headers.contains(task))tasks.put(r);
            else pending.put(r);
        }
        if(!prior.isEmpty())throw new IOException("缺少关联或墓碑");
        current.put("rows",tasks).put("unlinks",removed).put("pending",pending);
    }
    synchronized JSONObject run(String op,JSONObject in)throws Exception{
        JSONObject current=read();
        if(op.equals("cloudTasks"))
            return Engine.obj("stamp",current.getString("stamp"),"rev",current.getLong("rev"),
                "base",current.getJSONObject("base"),"rows",filtered(current,false),"links",filtered(current,true));
        if(op.equals("cloudTasklinks"))
            return Engine.obj("stamp",current.getString("stamp"),"rev",current.optLong("linkRev",0),
                "base",current.has("linkBase")?current.getJSONObject("linkBase"):new JSONObject(),
                "rows",edges(current),"deletedTasks",array(current,"retired"));
        if(op.equals("cloudTaskstamp"))return Engine.obj("stamp",current.getString("stamp"));
        if(!current.getString("stamp").equals(in.getString("stamp")))return Engine.obj("ok",false);
        if(op.equals("cloudTasklinkcommit")){
            long rev=current.optLong("linkRev",0);
            if(in.getLong("expected")!=rev||in.getLong("rev")<rev)return Engine.obj("ok",false);
            combine(current,filtered(current,false),in.getJSONArray("rows"));
            current.put("linkRev",in.getLong("rev")).put("linkBase",in.getJSONObject("base"));
        }else if(op.equals("cloudTaskcommit")){
            if(in.getLong("rev")<current.getLong("rev"))throw new IOException("长任务版本已变化");
            if(in.has("deletedTasks"))current.put("retired",in.getJSONArray("deletedTasks"));
            combine(current,in.getJSONArray("rows"),edges(current));
            current.put("base",in.getJSONObject("base")).put("rev",in.getLong("rev"));
        }else if(op.equals("taskRemove")){
            JSONArray rows=current.getJSONArray("rows"),keep=new JSONArray();
            String id=in.getString("id");
            if(!id.matches("T[A-F0-9]{12}|L?[0-9a-f]{32}"))throw new IOException("编号无效");
            if(id.matches("[0-9a-f]{32}")){
                for(int i=0;i<rows.length();i++){
                    JSONObject r=rows.getJSONObject(i);
                    if("milestone".equals(r.optString("kind"))&&id.equals(stageParent(r.optString("body"))))
                        throw new IOException("请先删除该阶段的小进度");
                }
            }
            for(int i=0;i<rows.length();i++){
                JSONObject item=rows.getJSONObject(i);
                if(!id.equals(item.getString("id"))&&!id.equals(item.optString("task_id")))keep.put(item);
                else if("link".equals(item.optString("kind"))){
                    JSONArray removed=current.optJSONArray("unlinks");
                    if(removed==null){removed=new JSONArray();current.put("unlinks",removed);}
                    removed.put(item.getString("id"));
                }
            }
            if(id.startsWith("T"))array(current,"retired").put(id);
            current.put("rows",keep);
        }else if(op.equals("taskSave")){
            JSONObject item=in.getJSONObject("item");
            if(item.has("ref_id")||"link".equals(item.optString("kind"))||item.getString("id").startsWith("L"))
                throw new IOException("请选择有效记忆进行关联");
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
            if("milestone".equals(item.optString("kind")))validateStageChange(all,item,at);
            if("milestone".equals(item.optString("kind"))&&"done".equals(item.optString("milestone_state"))){
                JSONObject prior=at<0?null:all.getJSONObject(at);
                if(!completionEvidence(item.optString("body"))||(prior!=null&&!"done".equals(prior.optString("milestone_state"))&&
                    prior.optString("body").equals(item.optString("body"))))throw new IOException("请填写实际完成依据");
            }
            if(!allowed)throw new IOException("任务已暂停、完成或移除");
            if(TaskMaterialFolders.manifest(item)){
                TaskMaterialFolders.validate(item);
                for(int i=0;i<all.length();i++){
                    JSONObject row=all.getJSONObject(i);
                    if(i!=at&&parent.equals(row.optString("task_id"))&&TaskMaterialFolders.manifest(row)&&
                       item.optString("title").equalsIgnoreCase(row.optString("title")))
                        throw new IOException("任务中已登记同名文件，请编辑现有登记");
                }
            }
            if(at<0)all.put(item);else all.put(at,item);
        }else throw new IOException("无效操作");
        return write(current);
    }
    // Local AI scope is separate from ordinary memories. Only task headers,
    // milestones and progress are exposed. Raw references, labels and attempts
    // retain their existing owner-controlled workflow.
    private static final java.util.regex.Pattern PRIVATE_TITLE=java.util.regex.Pattern.compile(
        "(?:登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|password|private.?key|access.?token)",java.util.regex.Pattern.CASE_INSENSITIVE);
    private static final java.util.regex.Pattern CREDENTIAL=java.util.regex.Pattern.compile(
        "(?:密码|口令|密钥|token|password|secret)\\s*[:=：]\\s*\\S{4,}|\\bsk-[A-Za-z0-9_-]{16,}|\\bBearer\\s+[A-Za-z0-9._~-]{20,}",java.util.regex.Pattern.CASE_INSENSITIVE);
    private static final java.util.regex.Pattern STAGE_PARENT=java.util.regex.Pattern.compile("^【所属阶段：([0-9a-f]{32})】\\n");
    private static String stageParent(String body){
        java.util.regex.Matcher m=STAGE_PARENT.matcher(body==null?"":body);
        return m.find()?m.group(1):"";
    }
    private static void validateStageChange(JSONArray rows,JSONObject item,int at)throws Exception{
        String id=item.getString("id"),task=item.optString("task_id"),parent=stageParent(item.optString("body"));
        JSONObject target=null;boolean hasChildren=false,unfinished=false;
        for(int i=0;i<rows.length();i++){
            if(i==at)continue;
            JSONObject r=rows.getJSONObject(i);
            if(!task.equals(r.optString("task_id"))||!"milestone".equals(r.optString("kind")))continue;
            if(r.getString("id").equals(parent))target=r;
            if(stageParent(r.optString("body")).equals(id)){
                hasChildren=true;
                if(!"done".equals(r.optString("milestone_state"))||!completionEvidence(r.optString("body")))unfinished=true;
            }
        }
        if(!parent.isEmpty()){
            if(parent.equals(id)||target==null||!stageParent(target.optString("body")).isEmpty()||hasChildren)
                throw new IOException("小进度只能属于同一任务的一级阶段");
            if("done".equals(target.optString("milestone_state"))&&completionEvidence(target.optString("body"))&&
               !"done".equals(item.optString("milestone_state")))throw new IOException("请先重新打开已完成的大阶段");
        }
        if(unfinished&&"done".equals(item.optString("milestone_state")))throw new IOException("请先完成并核实所有小进度");
    }
    private static boolean completionEvidence(String body){
        body=STAGE_PARENT.matcher(body).replaceFirst("");
        if(body.startsWith("【AI 建议】\n"))return false;
        String[] parts=body.split("\\n\\n(?:【完成依据】\\n|完成或状态变更依据：)",-1);
        return parts.length>1&&!parts[0].trim().isEmpty()&&!parts[parts.length-1].trim().isEmpty();
    }
    private static boolean aiSafe(JSONObject r){
        if(PRIVATE_TITLE.matcher(r.optString("title")).find())return false;
        for(String k:new String[]{"goal","body","next_step"})if(CREDENTIAL.matcher(r.optString(k)).find())return false;
        return true;
    }
    private static JSONObject aiView(JSONObject row,boolean header)throws Exception{
        JSONObject result=new JSONObject();
        String[] keys=header?new String[]{"id","title","goal","status","target_on","updated_at"}:
            new String[]{"id","task_id","kind","title","body","occurred_on","next_step","milestone_state","due_on","updated_at"};
        for(String k:keys)if(row.opt(k) instanceof String)result.put(k,row.getString(k));
        return result;
    }
    private static JSONObject aiHeader(JSONArray rows,String id)throws Exception{
        if(!id.matches("T[A-F0-9]{12}"))throw new IOException("Invalid task ID");
        JSONObject h=handoffRow(rows,id);
        if(h==null||h.has("task_id")||!h.has("status")||!aiSafe(h))throw new IOException("Task is unavailable");
        return h;
    }
    private static void aiKeys(JSONObject o,String... allowed)throws Exception{
        Set<String> keys=new HashSet<>(Arrays.asList(allowed));
        Iterator<String> it=o.keys();
        while(it.hasNext())if(!keys.contains(it.next()))throw new IOException("Unexpected field");
    }
    private static String aiOptional(JSONObject o,String key,int max)throws Exception{
        if(!o.has(key))return "";
        Object value=o.opt(key);
        if(!(value instanceof String)||((String)value).codePointCount(0,((String)value).length())>max)throw new IOException("Invalid field "+key);
        return ((String)value).trim();
    }
    private static String aiDate(JSONObject o,String key,boolean required,boolean evidence)throws Exception{
        String value=required?Engine.text(o,key,10):aiOptional(o,key,10);
        if(value.isEmpty()&&!required)return "";
        if(!value.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}")||value.startsWith("0000")||
           (evidence&&LocalDate.parse(value).isAfter(LocalDate.now()))||!LocalDate.parse(value).toString().equals(value))
            throw new IOException("Invalid date "+key);
        return value;
    }
    private static String aiChoice(JSONObject o,String key,String... choices)throws Exception{
        String value=Engine.text(o,key,20);
        if(!Arrays.asList(choices).contains(value))throw new IOException("Invalid "+key);
        return value;
    }
    private static String aiRequest(JSONObject o)throws Exception{
        String id=Engine.text(o,"request_id",36);
        if(!id.matches("[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"))throw new IOException("Invalid request ID");
        return id;
    }
    private static String aiDigest(String text)throws Exception{
        return Engine.hex(java.security.MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
    }
    private static String aiCanonical(Object o)throws Exception{
        if(o instanceof JSONObject){
            JSONObject obj=(JSONObject)o;List<String> keys=new ArrayList<>();
            obj.keys().forEachRemaining(keys::add);Collections.sort(keys);
            List<String> parts=new ArrayList<>();
            for(String k:keys)parts.add(JSONObject.quote(k)+":"+aiCanonical(obj.get(k)));
            return "{"+String.join(",",parts)+"}";
        }
        if(o instanceof JSONArray){
            JSONArray arr=(JSONArray)o;List<String> parts=new ArrayList<>();
            for(int i=0;i<arr.length();i++)parts.add(aiCanonical(arr.get(i)));
            return "["+String.join(",",parts)+"]";
        }
        if(o instanceof String)return JSONObject.quote((String)o);
        return String.valueOf(o);
    }
    private static String aiFingerprint(String op,JSONArray rows)throws Exception{
        JSONArray content=new JSONArray();
        for(int i=0;i<rows.length();i++){
            JSONObject row=new JSONObject(rows.getJSONObject(i).toString());row.remove("updated_at");content.put(row);
        }
        return aiDigest(op+"\n"+aiCanonical(content));
    }
    private static JSONObject aiReceipts(JSONObject current)throws Exception{
        JSONObject receipts=current.optJSONObject("mcp_receipts");
        if(receipts==null){receipts=new JSONObject();current.put("mcp_receipts",receipts);}
        return receipts;
    }
    private static JSONObject aiReplay(JSONObject current,String request,String fingerprint,String rowId,String taskId)throws Exception{
        JSONObject receipt=aiReceipts(current).optJSONObject(request);
        JSONArray rows=current.getJSONArray("rows");
        if(receipt!=null){
            if(!fingerprint.equals(receipt.optString("digest"))||!rowId.equals(receipt.optString("id"))||
               handoffRow(rows,rowId)==null)throw new IOException("Request conflicts or task was removed");
            aiHeader(rows,taskId);
            JSONObject actual=handoffRow(rows,rowId);
            if(!rowId.equals(taskId)&&(!taskId.equals(actual.optString("task_id"))||!"progress".equals(actual.optString("kind"))))
                throw new IOException("Request target changed");
            return Engine.obj("created",false,"task_id",taskId,"id",rowId,"stamp",current.getString("stamp"));
        }
        if(handoffRow(rows,rowId)!=null)throw new IOException("Request already exists; open the task instead");
        return null;
    }
    private static void aiRecordReceipt(JSONObject current,String request,String fingerprint,String rowId)throws Exception{
        aiReceipts(current).put(request,Engine.obj("digest",fingerprint,"id",rowId));
    }
    private static JSONObject aiEntry(String id,String parent,String kind,String title,String body,String day,String stamp)throws Exception{
        return Engine.obj("id",id,"task_id",parent,"kind",kind,"title",title,"body",body,"occurred_on",day,"updated_at",stamp);
    }
    synchronized JSONObject mcp(String op,JSONObject in)throws Exception{
        JSONObject current=read();JSONArray rows=current.getJSONArray("rows");
        String now=java.time.Instant.now().toString(),stamp=current.getString("stamp");
        if(op.equals("task_open")||op.equals("task_milestones")){
            aiKeys(in,"task_id","offset");
            String id=aiOptional(in,"task_id",13);
            Object value=in.opt("offset");int offset=value==null?0:in.getInt("offset");
            if(offset<0||(value!=null&&!(value instanceof Integer)))throw new IOException("Invalid page");
            if(op.equals("task_milestones")&&id.isEmpty())throw new IOException("Task required");
            List<JSONObject> selected=new ArrayList<>();
            JSONObject header=id.isEmpty()?null:aiHeader(rows,id);
            int perPage=header==null?20:5;
            for(int i=0;i<rows.length();i++){
                JSONObject r=rows.getJSONObject(i);
                if(!aiSafe(r))continue;
                if(header==null&&!r.has("task_id")&&r.has("status"))selected.add(aiView(r,true));
                else if(header!=null&&id.equals(r.optString("task_id"))&&
                    (r.optString("kind").equals("milestone")||op.equals("task_open")&&r.optString("kind").equals("progress")))selected.add(aiView(r,false));
            }
            JSONArray page=new JSONArray();
            int end=(int)Math.min((long)offset+perPage,selected.size());
            for(int i=offset;i<end;i++)page.put(selected.get(i));
            JSONObject out=Engine.obj("stamp",stamp,"next_offset",end<selected.size()?end:JSONObject.NULL);
            if(header==null)out.put("tasks",page);
            else {
                out.put("task",aiView(header,true)).put("entries",page);
                // Ending or cancelling a task is not evidence that its goal was met.
                if(op.equals("task_open")&&Arrays.asList("active","paused","done").contains(header.optString("status")))
                    out.put("lifecycle",Engine.obj("ended","done".equals(header.optString("status")),
                        "goal_achievement","unverified"));
            }
            return out;
        }
        if(op.equals("task_create")){
            aiKeys(in,"request_id","title","goal","occurred_on","target_on","milestones");
            String request=aiRequest(in),id="T"+aiDigest("shiyi-task-create-v1/"+request).substring(0,12).toUpperCase(Locale.ROOT);
            String day=aiDate(in,"occurred_on",true,true);
            JSONObject header=Engine.obj("id",id,"title",Engine.text(in,"title",100),"goal",Engine.text(in,"goal",2000),"status","active","updated_at",now);
            String target=aiDate(in,"target_on",false,false);
            if(!target.isEmpty())header.put("target_on",target);
            JSONArray desired=new JSONArray().put(header),milestones=in.getJSONArray("milestones");
            if(milestones.length()>50||!aiSafe(header))throw new IOException("Invalid task plan");
            for(int i=0;i<milestones.length();i++){
                JSONObject m=milestones.getJSONObject(i);aiKeys(m,"title","body","milestone_state","due_on");
                JSONObject entry=aiEntry(aiDigest("shiyi-task-milestone-v1/"+request+"/"+i).substring(0,32),id,"milestone",
                    Engine.text(m,"title",180),Engine.text(m,"body",8000),day,now)
                    .put("milestone_state",aiChoice(m,"milestone_state","planned","active"));
                String due=aiDate(m,"due_on",false,false);if(!due.isEmpty())entry.put("due_on",due);
                if(!aiSafe(entry))throw new IOException("Invalid task evidence");
                desired.put(entry);
            }
            String fingerprint=aiDigest(aiFingerprint(op,desired)+"\n"+day);
            JSONObject replay=aiReplay(current,request,fingerprint,id,id);if(replay!=null)return replay;
            for(int i=0;i<desired.length();i++)if(handoffRow(rows,desired.getJSONObject(i).getString("id"))!=null)throw new IOException("Task ID collision");
            for(int i=0;i<desired.length();i++)rows.put(desired.getJSONObject(i));
            aiRecordReceipt(current,request,fingerprint,id);
            JSONObject result=write(current);return result.put("created",true).put("task_id",id).put("id",id);
        }
        String parent=Engine.text(in,"task_id",13);JSONObject header=aiHeader(rows,parent);
        if(op.equals("task_add_progress")){
            aiKeys(in,"task_id","request_id","title","body","occurred_on","next_step");
            String request=aiRequest(in),id=request.replace("-","");
            JSONObject entry=aiEntry(id,parent,"progress",Engine.text(in,"title",180),Engine.text(in,"body",8000),aiDate(in,"occurred_on",true,true),now);
            String next=aiOptional(in,"next_step",320);if(!next.isEmpty())entry.put("next_step",next);
            if(!aiSafe(entry))throw new IOException("Invalid evidence");
            String fingerprint=aiFingerprint(op,new JSONArray().put(entry));
            JSONObject replay=aiReplay(current,request,fingerprint,id,parent);if(replay!=null)return replay;
            if(!"active".equals(header.optString("status")))throw new IOException("Task is not active");
            rows.put(entry);aiRecordReceipt(current,request,fingerprint,id);
            return write(current).put("created",true).put("task_id",parent).put("id",id);
        }
        if(!stamp.equals(Engine.text(in,"expected_stamp",64)))throw new IOException("Stale task state: reopen the task");
        if(op.equals("task_update")){
            aiKeys(in,"task_id","expected_stamp","title","goal","status","target_on");
            if(in.length()<=2)throw new IOException("No update fields");
            if(in.has("title"))header.put("title",Engine.text(in,"title",100));
            if(in.has("goal"))header.put("goal",Engine.text(in,"goal",2000));
            if(in.has("status"))header.put("status",aiChoice(in,"status","active","paused","done"));
            if(in.has("target_on")){
                String target=aiDate(in,"target_on",false,false);
                if(target.isEmpty())header.remove("target_on");else header.put("target_on",target);
            }
            if(!aiSafe(header))throw new IOException("Invalid task data");
            header.put("updated_at",now);
            return write(current).put("task_id",parent);
        }
        if(op.equals("task_set_milestone")){
            aiKeys(in,"task_id","entry_id","expected_stamp","milestone_state","evidence");
            if(!"active".equals(header.optString("status")))throw new IOException("Task is not active");
            String id=Engine.text(in,"entry_id",32),state=aiChoice(in,"milestone_state","planned","active","done"),evidence=aiOptional(in,"evidence",2000);
            JSONObject entry=handoffRow(rows,id);
            if(!id.matches("[0-9a-f]{32}")||entry==null||!parent.equals(entry.optString("task_id"))||!"milestone".equals(entry.optString("kind"))||!aiSafe(entry)||
               ("done".equals(state)&&evidence.isEmpty()))throw new IOException("Milestone or evidence unavailable");
            String body=entry.getString("body")+(evidence.isEmpty()?"":"\n\n完成或状态变更依据："+evidence);
            if(body.codePointCount(0,body.length())>8000)throw new IOException("Evidence is too long");
            entry.put("milestone_state",state).put("body",body).put("updated_at",now);
            int stageIndex=-1;
            for(int i=0;i<rows.length();i++)if(id.equals(rows.getJSONObject(i).optString("id"))){stageIndex=i;break;}
            validateStageChange(rows,entry,stageIndex);
            if(!aiSafe(entry))throw new IOException("Invalid evidence");
            return write(current).put("task_id",parent).put("id",id);
        }
        throw new IOException("Unknown task operation");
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
