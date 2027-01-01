package app.shiyi.memory;

import java.io.IOException;
import java.util.Map;
import java.util.SortedMap;
import java.util.TreeMap;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONObject;

final class MemoryRetention {
    static final int MAX_ROWS=100000;
    private static final Pattern ID=Pattern.compile("[0-9a-f]{32}");
    final String id,retention,changeId;

    MemoryRetention(String id,String retention,String changeId){
        this.id=id;this.retention=retention;this.changeId=changeId;
    }

    boolean taskOnly(){return "task_only".equals(retention);}
    static boolean validId(Object value){return value instanceof String&&ID.matcher((String)value).matches();}
    static boolean validMode(Object value){return "durable".equals(value)||"task_only".equals(value);}

    static SortedMap<String,MemoryRetention> parse(JSONArray rows)throws Exception{
        if(rows==null||rows.length()>MAX_ROWS)throw new IOException("保留策略格式无效");
        SortedMap<String,MemoryRetention> entries=new TreeMap<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.optJSONObject(i);
            if(row==null||row.length()!=3)throw new IOException("记忆保留策略格式无效");
            Object id=row.opt("id"),mode=row.opt("retention"),change=row.opt("change_id");
            if(!validId(id)||!validId(change)||!validMode(mode))
                throw new IOException("记忆保留策略格式无效");
            MemoryRetention entry=new MemoryRetention((String)id,(String)mode,(String)change);
            if(entries.put(entry.id,entry)!=null)throw new IOException("保留策略编号重复");
        }
        return entries;
    }

    static JSONArray json(Map<String,MemoryRetention> entries)throws Exception{
        JSONArray out=new JSONArray();
        for(MemoryRetention entry:entries.values())
            out.put(Engine.obj("id",entry.id,"retention",entry.retention,"change_id",entry.changeId));
        return out;
    }
}
