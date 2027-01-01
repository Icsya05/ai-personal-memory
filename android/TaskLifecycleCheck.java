package app.shiyi.memory;

import org.json.JSONArray;
import org.json.JSONObject;

/** Synthetic JVM check: closing a task does not prove the goal was achieved. */
public final class TaskLifecycleCheck {
    public static void main(String[] args)throws Exception{
        TaskStore store=new TaskStore(new TaskStore.Disk(){
            byte[] bytes;
            public byte[] load(){return bytes;}
            public void save(byte[] value){bytes=value;}
        });
        String id="TABCDEF123456";
        JSONObject task=Engine.obj("id",id,"title","Synthetic task","goal","Learn a skill","status","done");
        JSONObject state=store.run("cloudTaskcommit",Engine.obj("stamp","initial","rev",1,
            "base",new JSONObject(),"rows",new JSONArray().put(task)));
        JSONObject result=store.mcp("task_open",Engine.obj("task_id",id));
        JSONObject lifecycle=result.getJSONObject("lifecycle");
        if(!lifecycle.getBoolean("ended")||!"unverified".equals(lifecycle.getString("goal_achievement")))
            throw new AssertionError("Closure was confused with achievement");
        JSONObject reopened=store.run("taskSave",Engine.obj("stamp",state.getString("stamp"),
            "item",task.put("status","active")));
        lifecycle=store.mcp("task_open",Engine.obj("task_id",id)).getJSONObject("lifecycle");
        if(lifecycle.getBoolean("ended")||!"unverified".equals(lifecycle.getString("goal_achievement")))
            throw new AssertionError("Reopen must not imply achievement");
        System.out.println("PASS Android task closure and goal achievement are independent");
    }
}
