package app.shiyi.memory;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.Instant;
import java.util.*;
import java.util.regex.Pattern;
import org.json.*;

/** Reference data is a separate native archive, not ordinary personal memories. */
final class ReferenceStore {
    interface Disk {byte[] load() throws Exception;void save(byte[] bytes)throws Exception;}
    private final Disk disk;
    ReferenceStore(Disk disk){this.disk=disk;}
    private static final String[] FIELDS={"subject","topic","kind","text","body","section","occurred_on","valid_until","updated_at"};
    private static final int[] LIMIT={10,150,30,8000,1500000,150,10,10,64};
    private static final Set<String> KINDS=new HashSet<>(Arrays.asList("skill","goal","time","constraint","experience","decision","preference","unclassified","background","exercise","knowledge","task"));
    private static final Pattern PRIVATE=Pattern.compile("登录密码|同步口令|恢复码|私钥|API.?密钥|身份证号?|银行卡|银行账号|验证码|account.?password|private.?key|access.?token",Pattern.CASE_INSENSITIVE);
    private static final Pattern CREDENTIAL=Pattern.compile("(?:密码|口令|密钥|token|password|secret)\\s*[:=：]\\s*\\S{4,}|\\bsk-[A-Za-z0-9_-]{16,}|\\bBearer\\s+[A-Za-z0-9._~-]{20,}",Pattern.CASE_INSENSITIVE);
    static boolean safeAI(String topic,String text){return !PRIVATE.matcher(topic).find()&&!CREDENTIAL.matcher(text).find();}
    private static boolean eligible(JSONObject row){
        String day=LocalDate.now().toString();
        return !row.optBoolean("deleted")&&row.optString("occurred_on").compareTo(day)<=0&&row.optString("valid_until","9999-12-31").compareTo(day)>=0;
    }
    private static JSONObject metadata(JSONObject row)throws Exception{
        return Engine.obj("document_id",row.getString("id"),"subject","reference","topic",row.getString("topic"),"kind",row.getString("kind"),
            "section",row.optString("section"),"occurred_on",row.getString("occurred_on"),"updated_at",row.getString("updated_at"),"version",digest(row));
    }
    private static void keys(JSONObject input,String... fields)throws Exception{
        Set<String> allowed=new HashSet<>(Arrays.asList(fields));
        Iterator<String> it=input.keys();while(it.hasNext())if(!allowed.contains(it.next()))throw new IOException("Unexpected reference field");
    }
    private static int integer(JSONObject in,String key,int fallback,int min,int max)throws Exception{
        Object v=in.opt(key);if(v==null)return fallback;
        if(!(v instanceof Integer)||((Integer)v)<min||((Integer)v)>max)throw new IOException("Invalid "+key);
        return (Integer)v;
    }
    private static String slice(String body,int offset,int limit){
        int count=body.codePointCount(0,body.length()),start=body.offsetByCodePoints(0,Math.min(count,offset));
        return body.substring(start,body.offsetByCodePoints(start,Math.min(count-offset,limit)));
    }
    synchronized JSONObject mcp(String op,JSONObject in)throws Exception{
        JSONObject state=read();Map<String,JSONObject> rows=parse(state.getJSONArray("rows"));
        if(op.equals("reference_search")){
            keys(in,"query","offset","limit");
            Object q=in.opt("query");if(q!=null&&(!(q instanceof String)||((String)q).codePointCount(0,((String)q).length())>200))throw new IOException("Invalid reference query");
            String query=q==null?"":((String)q).trim().toLowerCase(Locale.ROOT);
            int offset=integer(in,"offset",0,0,Integer.MAX_VALUE),limit=integer(in,"limit",6,1,6);
            List<JSONObject> found=new ArrayList<>();
            for(JSONObject row:rows.values()){
                if(!eligible(row))continue;
                String topic=row.optString("topic").toLowerCase(Locale.ROOT),text=row.optString("text").toLowerCase(Locale.ROOT),body=row.optString("body"),lower=body.toLowerCase(Locale.ROOT);
                if(!query.isEmpty()&&!topic.contains(query)&&!text.contains(query)&&!lower.contains(query)&&!row.optString("section").toLowerCase(Locale.ROOT).contains(query))continue;
                int pos=query.isEmpty()?0:Math.max(0,lower.indexOf(query)-150);
                pos=Math.min(pos,body.length());if(pos>0&&pos<body.length()&&Character.isLowSurrogate(body.charAt(pos)))pos--;
                int start=body.codePointCount(0,pos);
                found.add(metadata(row).put("excerpt",slice(body,start,1200)).put("_rank",query.isEmpty()||topic.contains(query)?0:text.contains(query)?1:2));
            }
            found.sort(Comparator.comparingInt(r->r.optInt("_rank")));
            JSONArray result=new JSONArray();int end=(int)Math.min((long)offset+limit,found.size());
            for(int i=offset;i<end;i++){JSONObject r=found.get(i);r.remove("_rank");result.put(r);}
            return Engine.obj("results",result,"next_offset",end<found.size()?end:JSONObject.NULL,"stamp",state.getString("stamp"));
        }
        if(op.equals("reference_create")){
            keys(in,"request_id","topic","kind","text","body","section","occurred_on","valid_until");
            String request=Engine.text(in,"request_id",36);
            if(!request.matches("[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"))throw new IOException("Invalid reference request ID");
            String id=request.replace("-","");
            JSONObject desired=Engine.obj("id",id,"subject","reference","kind","knowledge","updated_at",Instant.now().toString());
            for(String k:FIELDS)if(in.has(k))desired.put(k,in.get(k));
            desired=validate(desired);if(!eligible(desired))throw new IOException("Reference dates unavailable");
            JSONObject old=rows.get(id);
            if(old!=null){
                if(old.optBoolean("deleted"))throw new IOException("Reference was removed");
                JSONObject same=new JSONObject(desired.toString()).put("updated_at",old.getString("updated_at"));
                if(!digest(same).equals(digest(old)))throw new IOException("Reference request conflicts");
                return Engine.obj("document_id",id,"created",false,"status","saved","scope","local","version",digest(old));
            }
            rows.put(id,desired);write(state,rows);
            return Engine.obj("document_id",id,"created",true,"status","saved","scope","local","version",digest(desired));
        }
        String id=Engine.text(in,"document_id",32);JSONObject old=rows.get(id);
        if(old==null||!eligible(old))throw new IOException("Reference unavailable");
        String version=digest(old);
        if(op.equals("reference_read")){
            keys(in,"document_id","offset","limit","expected_version");
            int offset=integer(in,"offset",0,0,Integer.MAX_VALUE),limit=integer(in,"limit",3000,1,3000);
            String expected=in.optString("expected_version");
            if((offset>0&&expected.isEmpty())||(!expected.isEmpty()&&!version.equals(expected)))throw new IOException("Reference changed; restart reading");
            String body=old.getString("body");int count=body.codePointCount(0,body.length());
            if(offset>count)throw new IOException("Invalid reference offset");
            return metadata(old).put("text",slice(body,offset,limit)).put("next_offset",(long)offset+limit<count?offset+limit:JSONObject.NULL);
        }
        if(!version.equals(Engine.text(in,"expected_version",64)))throw new IOException("Reference changed");
        JSONObject desired;
        if(op.equals("reference_remove")){
            keys(in,"document_id","expected_version");desired=Engine.obj("id",id,"deleted",true);
        }else if(op.equals("reference_update")){
            keys(in,"document_id","expected_version","topic","kind","text","body","section","occurred_on","valid_until");
            if(in.length()<=2)throw new IOException("No changes");
            desired=new JSONObject(old.toString());
            for(String k:FIELDS)if(in.has(k))desired.put(k,in.get(k));
            desired.put("updated_at",Instant.now().toString());desired=validate(desired);
            if(!eligible(desired))throw new IOException("Reference dates unavailable");
        }else throw new IOException("Unknown reference operation");
        recordEdit(state,old,desired);
        rows.put(id,desired);write(state,rows);
        return Engine.obj("document_id",id,"status","saved","scope","local","version",digest(desired),"deleted",desired.optBoolean("deleted"));
    }
    synchronized byte[] exportArchive(char[] password)throws Exception{
        JSONObject state=read(),copies=new JSONObject();
        JSONObject restored=state.optJSONObject("restored");
        if(restored!=null){
            for(Iterator<String> it=restored.keys();it.hasNext();){
                String id=it.next(),source=restored.getString(id);
                if(!id.equals(source))copies.put(id,source);
            }
        }
        JSONObject archive=Engine.obj("referenceArchive",1,"rows",state.getJSONArray("rows"));
        if(copies.length()!=0)archive.put("restored",copies);
        byte[] clear=archive.toString().getBytes(StandardCharsets.UTF_8);
        try{return Archive.pack(clear,password);}finally{Arrays.fill(clear,(byte)0);}
    }
    static final class Preview{
        final String stamp;
        final Map<String,JSONObject> rows;
        final JSONObject origins;
        final int count;
        Preview(String stamp,Map<String,JSONObject> rows,JSONObject origins){
            this.stamp=stamp;this.rows=rows;this.origins=origins;this.count=(int)rows.values().stream().filter(r->!r.optBoolean("deleted")).count();
        }
    }
    synchronized Preview preview(byte[] archive,char[] password)throws Exception{
        byte[] clear=Archive.unpack(archive,password);
        JSONObject data;
        try{
            if(clear.length>12*1024*1024)throw new IOException("Reference archive exceeds local capacity");
            data=new JSONObject(new String(clear,StandardCharsets.UTF_8));
        }finally{Arrays.fill(clear,(byte)0);}
        keys(data,"referenceArchive","rows","restored");
        if(!Integer.valueOf(1).equals(data.opt("referenceArchive")))throw new IOException("Invalid reference archive");
        Map<String,JSONObject> rows=parse(data.getJSONArray("rows"));
        return new Preview(read().getString("stamp"),rows,origins(data,rows));
    }
    synchronized void restore(Preview preview)throws Exception{
        JSONObject current=read();
        if(!preview.stamp.equals(current.getString("stamp")))throw new IOException("Reference archive changed; preview again");
        Map<String,JSONObject> rows=parse(current.getJSONArray("rows"));
        JSONObject restored=origins(current,rows);
        for(JSONObject row:preview.rows.values()){
            String id=row.getString("id"),source=preview.origins.optString(id,id);
            JSONObject old=rows.get(id);
            if(old==null){
                rows.put(id,row);
                restored.put(id,source);
            }else if(!old.optBoolean("deleted")&&!row.optBoolean("deleted")&&
                !digest(old).equals(digest(new JSONObject(row.toString()).put("updated_at",old.getString("updated_at"))))){
                String copy=Engine.hex(java.security.MessageDigest.getInstance("SHA-256").digest(
                    ("backup-reference/"+id+"/"+digest(row)).getBytes(StandardCharsets.UTF_8))).substring(0,32);
                if(!rows.containsKey(copy)){
                    rows.put(copy,new JSONObject(row.toString()).put("id",copy));
                    restored.put(copy,source);
                }
            }
        }
        current.put("restored",restored);
        write(current,rows);
    }
    private JSONObject read()throws Exception{
        byte[] bytes=disk.load();
        if(bytes==null)return Engine.obj("stamp","initial","rev",0,"base",JSONObject.NULL,"rows",new JSONArray());
        JSONObject current=new JSONObject(new String(bytes,StandardCharsets.UTF_8));
        current.getString("stamp");current.getLong("rev");
        origins(current,parse(current.getJSONArray("rows")));
        if(!current.isNull("base"))current.getJSONObject("base");
        return current;
    }
    private static void recordEdit(JSONObject state,JSONObject old,JSONObject desired)throws Exception{
        JSONObject restored=state.optJSONObject("restored");
        String id=desired.getString("id");
        if(restored!=null&&restored.has(id)&&old!=null&&!desired.optBoolean("deleted")&&
            !digest(old).equals(digest(new JSONObject(desired.toString()).put("updated_at",old.getString("updated_at"))))){
            restored.remove(id);
        }
    }
    private static JSONObject origins(JSONObject state,Map<String,JSONObject> rows)throws Exception{
        if(!state.has("restored"))return new JSONObject();
        JSONObject restored=state.getJSONObject("restored");
        for(Iterator<String> it=restored.keys();it.hasNext();){
            String id=it.next();
            Object source=restored.get(id);
            if(!rows.containsKey(id)||!(source instanceof String)||!((String)source).matches("[a-f0-9]{32}"))
                throw new IOException("Invalid reference restore source");
        }
        return restored;
    }
    static JSONObject validate(JSONObject row)throws Exception{
        Object rawId=row.opt("id");
        if(!(rawId instanceof String)||!((String)rawId).matches("[a-f0-9]{32}"))throw new IOException("Invalid reference ID");
        String id=(String)rawId;
        if(Boolean.TRUE.equals(row.opt("deleted"))){
            if(row.length()!=2)throw new IOException("Invalid reference tombstone");
            return Engine.obj("id",id,"deleted",true);
        }
        Set<String> allowed=new HashSet<>(Arrays.asList(FIELDS));allowed.add("id");
        Iterator<String> keys=row.keys();while(keys.hasNext())if(!allowed.contains(keys.next()))throw new IOException("Unexpected reference field");
        JSONObject out=Engine.obj("id",id);
        for(int i=0;i<FIELDS.length;i++){
            Object v=row.opt(FIELDS[i]);
            if(v==null||v==JSONObject.NULL)continue;
            if(!(v instanceof String)||((String)v).codePointCount(0,((String)v).length())>LIMIT[i])throw new IOException("Invalid reference field");
            String text=(String)v;
            for(int at=0;at<text.length();at++){
                char c=text.charAt(at);
                if(Character.isHighSurrogate(c)){if(at+1>=text.length()||!Character.isLowSurrogate(text.charAt(++at)))throw new IOException("Invalid Unicode");}
                else if(Character.isLowSurrogate(c))throw new IOException("Invalid Unicode");
            }
            if(!text.isEmpty())out.put(FIELDS[i],text);
        }
        if(!"reference".equals(out.optString("subject"))||!KINDS.contains(out.optString("kind")))throw new IOException("Invalid reference type");
        for(String field:new String[]{"topic","text","body","occurred_on","updated_at"})if(out.optString(field).trim().isEmpty())throw new IOException("Incomplete reference");
        for(String field:new String[]{"occurred_on","valid_until"})if(out.has(field)){
            String day=out.getString(field);
            if(!day.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}")||day.startsWith("0000")||!LocalDate.parse(day).toString().equals(day))throw new IOException("Invalid date");
        }
        OffsetDateTime.parse(out.getString("updated_at"));
        if(PRIVATE.matcher(out.optString("topic")).find()||PRIVATE.matcher(out.optString("section")).find())throw new IOException("Credential in reference");
        for(String key:new String[]{"text","body","section"})if(CREDENTIAL.matcher(out.optString(key)).find())throw new IOException("Credential in reference");
        return out;
    }
    private static String quote(String s){
        // Match JSON.stringify exactly, including unescaped slashes and Unicode.
        StringBuilder out=new StringBuilder("\"");
        for(int i=0;i<s.length();i++){
            char c=s.charAt(i);
            switch(c){
                case '"':out.append("\\\"");break;
                case '\\':out.append("\\\\");break;
                case '\b':out.append("\\b");break;
                case '\f':out.append("\\f");break;
                case '\n':out.append("\\n");break;
                case '\r':out.append("\\r");break;
                case '\t':out.append("\\t");break;
                default:if(c<32)out.append(String.format(Locale.ROOT,"\\u%04x",(int)c));else out.append(c);
            }
        }
        return out.append('"').toString();
    }
    static String digest(JSONObject input)throws Exception{
        JSONObject row=validate(input);
        StringBuilder json=new StringBuilder("{\"id\":").append(quote(row.getString("id")));
        if(row.optBoolean("deleted"))json.append(",\"deleted\":true");
        else for(String k:FIELDS)if(row.has(k))json.append(",").append(quote(k)).append(":").append(quote(row.getString(k)));
        return Engine.hex(java.security.MessageDigest.getInstance("SHA-256").digest(json.append("}").toString().getBytes(StandardCharsets.UTF_8)));
    }
    private static Map<String,JSONObject> parse(JSONArray rows)throws Exception{
        Map<String,JSONObject> result=new TreeMap<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=validate(rows.getJSONObject(i));String id=row.getString("id");
            if(result.put(id,row)!=null)throw new IOException("Duplicate reference ID");
        }
        return result;
    }
    private JSONObject write(JSONObject current,Map<String,JSONObject> rows)throws Exception{
        JSONArray array=new JSONArray();for(JSONObject row:rows.values())array.put(row);
        String stamp=UUID.randomUUID().toString();
        current.put("rows",array).put("stamp",stamp);
        byte[] bytes=current.toString().getBytes(StandardCharsets.UTF_8);
        if(bytes.length>12*1024*1024)throw new IOException("Reference archive exceeds local capacity");
        disk.save(bytes);
        return Engine.obj("ok",true,"stamp",stamp);
    }
    synchronized JSONObject run(String op,JSONObject in)throws Exception{
        JSONObject current=read();
        if(op.equals("referenceArchive")||op.equals("cloudReferences"))return current;
        if(op.equals("cloudReferencestamp"))return Engine.obj("stamp",current.getString("stamp"));
        if(!current.getString("stamp").equals(in.optString("stamp")))return Engine.obj("ok",false);
        Map<String,JSONObject> rows=parse(current.getJSONArray("rows"));
        if(op.equals("cloudReferencecommit")){
            long rev=in.getLong("rev");JSONObject base=in.getJSONObject("base");
            Map<String,JSONObject> incoming=parse(in.getJSONArray("rows"));
            if(rev<current.getLong("rev")||rev>9007199254740991L||base.length()!=incoming.size())throw new IOException("Reference snapshot conflict");
            JSONObject restored=origins(current,rows);
            for(Map.Entry<String,JSONObject> entry:rows.entrySet()){
                String id=entry.getKey();
                if(incoming.containsKey(id))continue;
                String source=restored.optString(id);
                if(source.isEmpty()||(!entry.getValue().optBoolean("deleted")&&!incoming.containsKey(source)))
                    throw new IOException("Reference snapshot conflict");
            }
            for(JSONObject row:incoming.values())if(!digest(row).equals(base.optString(row.getString("id"))))throw new IOException("Reference receipt mismatch");
            current.remove("restored");
            current.put("rev",rev).put("base",base);
            return write(current,incoming);
        }
        String id=in.optString("id");
        if(op.equals("referenceRemove")){
            if(in.length()!=2||!rows.containsKey(id)||rows.get(id).optBoolean("deleted"))throw new IOException("Reference unavailable");
            rows.put(id,Engine.obj("id",id,"deleted",true));
        }else if(op.equals("referenceSave")){
            Set<String> allowed=new HashSet<>(Arrays.asList(FIELDS));allowed.remove("subject");allowed.remove("updated_at");allowed.add("stamp");allowed.add("id");
            Iterator<String> keys=in.keys();while(keys.hasNext())if(!allowed.contains(keys.next()))throw new IOException("Unexpected reference edit field");
            JSONObject row;
            if(in.has("id")){
                if(!rows.containsKey(id)||rows.get(id).optBoolean("deleted"))throw new IOException("Reference unavailable");
                row=new JSONObject(rows.get(id).toString());
            }else{id=TaskStore.uuid();row=Engine.obj("id",id);}
            for(String k:FIELDS)if(in.has(k))row.put(k,in.get(k));
            row.put("subject","reference").put("updated_at",Instant.now().toString());
            JSONObject desired=validate(row);
            recordEdit(current,rows.get(id),desired);
            rows.put(id,desired);
        }else throw new IOException("Unknown reference operation");
        return write(current,rows).put("id",id);
    }
}
