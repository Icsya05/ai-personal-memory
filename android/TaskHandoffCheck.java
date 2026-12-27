package app.shiyi.memory;

import java.io.IOException;
import java.time.LocalDate;
import org.json.JSONArray;
import org.json.JSONObject;

public final class TaskHandoffCheck {
    private static final String TASK="T123456789ABC", ENTRY="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private static final String PROGRESS="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    private static final LocalDate TODAY=LocalDate.of(2026,12,27);

    private static void denied(TaskStore store, JSONObject request)throws Exception{
        try{
            store.checkHandoff(request,TODAY);
            throw new AssertionError("invalid snapshot was accepted");
        }catch(IOException expected){}
    }

    public static void main(String[] args)throws Exception{
        TaskStore store=new TaskStore(new TaskStore.Disk(){
            byte[] data;
            public byte[] load(){return data;}
            public void save(byte[] value){data=value;}
        });
        JSONObject task=Engine.obj("id",TASK,"status","active");
        JSONObject entry=Engine.obj("id",ENTRY,"task_id",TASK,"kind","attempt","occurred_on","2026-12-26");
        JSONObject progress=Engine.obj("id",PROGRESS,"task_id",TASK,"kind","progress","occurred_on","2026-12-25");
        JSONObject saved=store.run("cloudTaskcommit",Engine.obj("stamp","initial","rev",1,"base",new JSONObject(),
            "rows",new JSONArray().put(task).put(entry).put(progress)));
        JSONObject handoff=Engine.obj("stamp",saved.getString("stamp"),"taskId",TASK,"entryId",ENTRY,
            "progressId",PROGRESS,"repeatId","");
        store.checkHandoff(handoff,TODAY);
        denied(store,new JSONObject(handoff.toString()).put("taskId","T000000000000"));
        denied(store,new JSONObject(handoff.toString()).put("progressId",ENTRY));
        denied(store,new JSONObject(handoff.toString()).put("repeatId",PROGRESS));
        JSONObject updated=store.run("taskSave",Engine.obj("stamp",handoff.getString("stamp"),
            "item",entry.put("valid_until","2026-12-26")));
        denied(store,handoff);
        handoff.put("stamp",updated.getString("stamp"));
        denied(store,handoff);
        JSONObject removed=store.run("taskRemove",Engine.obj("stamp",handoff.getString("stamp"),"id",ENTRY));
        denied(store,handoff.put("stamp",removed.getString("stamp")));
        String retestId="cccccccccccccccccccccccccccccccc";
        entry.remove("valid_until");
        entry.put("ability","限时　口试").put("knowledge","计数");
        JSONObject retest=Engine.obj("id",retestId,"task_id",TASK,"kind","attempt","occurred_on","2026-12-27",
            "ability","限时 口试","knowledge","计数","stage","独立完成");
        JSONObject current=store.run("cloudTaskcommit",Engine.obj("stamp",handoff.getString("stamp"),"rev",2,
            "base",new JSONObject(),"rows",new JSONArray().put(task).put(entry).put(retest)));
        handoff.put("stamp",current.getString("stamp")).put("progressId","").put("repeatId",retestId);
        store.checkHandoff(handoff,TODAY);
        JSONObject across=store.run("taskSave",Engine.obj("stamp",handoff.getString("stamp"),
            "item",retest.put("ability","书面作答")));
        denied(store,handoff.put("stamp",across.getString("stamp")));
        entry.put("ability","复合函数求导");
        retest.put("ability","复合函数求导");
        JSONObject unknown=store.run("cloudTaskcommit",Engine.obj("stamp",handoff.getString("stamp"),"rev",3,
            "base",new JSONObject(),"rows",new JSONArray().put(task).put(entry).put(retest)));
        denied(store,handoff.put("stamp",unknown.getString("stamp")));
        JSONObject material=Engine.obj("id",ENTRY,"task_id",TASK,"kind","material",
            "occurred_on","2026-12-26","body","第一页哨兵\f第二页哨兵","valid_until","2026-12-27");
        JSONObject pages=store.run("cloudTaskcommit",Engine.obj("stamp",handoff.getString("stamp"),"rev",4,
            "base",new JSONObject(),"rows",new JSONArray().put(task).put(material)));
        handoff.put("stamp",pages.getString("stamp")).put("repeatId","").put("pageIndex",1);
        store.checkHandoff(handoff,TODAY);
        denied(store,new JSONObject(handoff.toString()).put("pageIndex",2));
        JSONObject expired=store.run("taskSave",Engine.obj("stamp",handoff.getString("stamp"),
            "item",material.put("valid_until","2026-12-26")));
        denied(store,handoff.put("stamp",expired.getString("stamp")));
        JSONObject gone=store.run("taskRemove",Engine.obj("stamp",handoff.getString("stamp"),"id",ENTRY));
        denied(store,handoff.put("stamp",gone.getString("stamp")));
        System.out.println("PASS native task handoff stamp, ownership, expiry/deletion, selected page, same-mode and cross-mode retest");
    }
}
