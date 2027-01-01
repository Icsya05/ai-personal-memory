package app.shiyi.memory;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.LocalDate;
import java.util.Arrays;
import java.util.Comparator;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.stream.Stream;
import org.json.JSONArray;
import org.json.JSONObject;

import static app.shiyi.memory.Engine.obj;

public final class MemoryRetentionCheck {
    private static final String ALPHA="T123456789ABC", BETA="T123456789ABD", LATE_TASK="T123456789ABE";
    private static final String LATE="00000000000000000000000000000000", COPY="22222222222222222222222222222222";
    private static final String CHANGE="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", RESET="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    private static final String LINK="Lcccccccccccccccccccccccccccccccc";
    private static final String TOPIC="Fixture retention token";
    private static final String TODAY=LocalDate.now().toString();

    private static void require(boolean condition,String message){
        if(!condition)throw new AssertionError(message);
    }

    private static final class TestDisk implements TaskStore.Disk {
        byte[] data;
        public byte[] load(){return data;}
        public void save(byte[] value){data=value;}
    }

    private static Engine engine(Path path,TestDisk disk)throws Exception{
        Engine engine=new Engine(path.toFile());
        engine.tasks=new TaskStore(disk);
        return engine;
    }

    private static JSONObject state(Engine engine)throws Exception{
        return engine.run("cloudRetention",obj());
    }

    private static boolean commit(Engine engine,JSONObject state,JSONArray rows)throws Exception{
        return engine.run("cloudRetentionCommit",obj("stamp",state.getString("stamp"),"rows",rows)).getBoolean("ok");
    }

    private static void invalid(Engine engine,JSONObject state,JSONArray rows)throws Exception{
        try{
            commit(engine,state,rows);
            throw new AssertionError("Invalid register accepted");
        }catch(IOException expected){}
        require(state.toString().equals(state(engine).toString()),"Invalid register changed state");
    }

    private static JSONObject localPolicy(Engine engine,String id,int version,String mode)throws Exception{
        return engine.run("taskRetention",obj("memory_id",id,"memory_version",version,"retention",mode));
    }

    private static void localPolicyDenied(Engine engine,String id,int version,String mode)throws Exception{
        JSONObject before=state(engine);
        try{
            localPolicy(engine,id,version,mode);
            throw new AssertionError("Invalid local retention edit was accepted");
        }catch(IOException expected){}
        require(before.toString().equals(state(engine).toString()),"Rejected local edit changed the store");
    }

    private static JSONObject policy(String id,String mode,String change)throws Exception{
        return obj("id",id,"retention",mode,"change_id",change);
    }

    private static JSONObject memory(JSONArray rows,String id)throws Exception{
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            if(id.equals(row.getString("id")))return row;
        }
        return null;
    }

    private static JSONObject listed(Engine engine,String id)throws Exception{
        return memory(engine.run("list",obj()).getJSONArray("memories"),id);
    }

    private static String taskStamp(Engine engine)throws Exception{
        return engine.tasks.run("cloudTaskstamp",obj()).getString("stamp");
    }

    private static JSONObject header(String id,String status)throws Exception{
        return obj("id",id,"status",status,"title","Fixture task","goal","Synthetic work","updated_at",Instant.now().toString());
    }

    private static void status(Engine engine,String id,String status)throws Exception{
        require(engine.tasks.run("taskSave",obj("stamp",taskStamp(engine),"item",header(id,status)))
            .getBoolean("ok"),"Task update failed");
    }

    private static void attach(Engine engine,String task,String id)throws Exception{
        require(engine.run("taskAttach",obj("task_id",task,"ref_id",id,"ref_version",1,
            "expected_stamp",taskStamp(engine))).getBoolean("ok"),"Attach failed");
    }

    private static JSONObject call(Engine engine,String tool,JSONObject args,boolean error)throws Exception{
        JSONObject result=engine.rpc(obj("method","tools/call","params",obj("name",tool,"arguments",args)));
        require(result.getBoolean("isError")==error,tool+" permission result");
        return new JSONObject(result.getJSONArray("content").getJSONObject(0).getString("text"));
    }

    private static JSONArray recall(Engine engine)throws Exception{
        return call(engine,"recall",obj("query",TOPIC),false).getJSONArray("evidence");
    }

    private static JSONArray taskRecall(Engine engine,String task)throws Exception{
        return call(engine,"task_recall",obj("task_id",task,"query",TOPIC),false).getJSONArray("linked");
    }

    private static void ordinaryCommit(Engine engine,JSONObject... rows)throws Exception{
        String stamp=engine.run("cloudStamp",obj()).getString("stamp");
        require(engine.run("cloudCommit",obj("stamp",stamp,"changes",new JSONArray(Arrays.asList(rows))))
            .getBoolean("ok"),"Ordinary cloud commit failed");
    }

    private static JSONObject ordinaryRow(String id)throws Exception{
        return obj("id",id,"topic",TOPIC,"text","Synthetic late record","kind","experience","occurred_on",TODAY);
    }

    private static void checkConcurrentCAS(Engine engine,JSONObject before,JSONArray first,JSONArray second)throws Exception{
        ExecutorService pool=Executors.newFixedThreadPool(2);
        CountDownLatch ready=new CountDownLatch(1);
        try{
            Future<Boolean> a=pool.submit(()->{ready.await();return commit(engine,before,first);});
            Future<Boolean> b=pool.submit(()->{ready.await();return commit(engine,before,second);});
            ready.countDown();
            require(a.get()!=b.get(),"Exactly one concurrent CAS must succeed");
        }finally{pool.shutdownNow();}
    }

    private static void lifecycle(Path root)throws Exception{
        Path file=root.resolve("memories.json");
        TestDisk disk=new TestDisk();
        Engine writer=engine(file,disk);
        String id=writer.run("save",obj("topic",TOPIC,"text","Synthetic shared record","share",true)).getString("id");
        require(new String(Files.readAllBytes(file),StandardCharsets.UTF_8).startsWith("["),"Initial legacy file layout");

        Engine engine=engine(file,disk);
        require(state(engine).getJSONArray("rows").length()==0,"Legacy file has no explicit registers");
        require(!listed(engine,id).optBoolean("shadowed")&&"durable".equals(listed(engine,id).getString("task_retention")),
            "Legacy memory defaults to durable");
        localPolicyDenied(engine,id,1,"task_only");
        JSONObject beforeTasks=state(engine);
        status(engine,ALPHA,"active");
        status(engine,BETA,"active");
        attach(engine,ALPHA,id);
        attach(engine,BETA,id);
        require(!commit(engine,beforeTasks,new JSONArray()),"Task mutation must invalidate a retention stamp");
        localPolicyDenied(engine,id,2,"task_only");
        require(localPolicy(engine,id,1,"task_only").getBoolean("ok"),"Suitable local choice succeeds without login");
        JSONObject chosen=memory(state(engine).getJSONArray("rows"),id);
        require("task_only".equals(listed(engine,id).getString("task_retention"))&&"task_only".equals(chosen.getString("retention"))
            &&chosen.getString("change_id").matches("[0-9a-f]{32}"),"Local choice sets UI metadata and a versioned register");

        JSONObject beforeMemory=state(engine);
        String privateId=engine.run("save",obj("topic",TOPIC,"text","Synthetic private record")).getString("id");
        require(!commit(engine,beforeMemory,new JSONArray()),"Memory mutation must invalidate a retention stamp");

        JSONObject beforeRegister=state(engine);
        JSONArray selected=new JSONArray().put(policy(id,"task_only",CHANGE)).put(policy(LATE,"task_only",CHANGE));
        checkConcurrentCAS(engine,beforeRegister,selected,selected);
        JSONObject registered=state(engine);
        require(!commit(engine,beforeRegister,selected),"Retention mutation must invalidate a retention stamp");
        require(LATE.equals(registered.getJSONArray("rows").getJSONObject(0).getString("id")),"Register is ordered by ID");
        invalid(engine,registered,null);
        invalid(engine,registered,new JSONArray().put(policy(id,"task_only",CHANGE)));
        invalid(engine,registered,new JSONArray(registered.getJSONArray("rows").toString()).put(policy(id,"durable",RESET)));
        invalid(engine,registered,new JSONArray().put(policy(id,"bad",CHANGE)));
        invalid(engine,registered,new JSONArray().put(policy(id,"task_only","short")));
        invalid(engine,registered,new JSONArray().put(policy(id,"task_only",CHANGE).put("unexpected",0)));

        try{
            engine.run("start",obj("tasks",true));
            require(memory(recall(engine),id)!=null,"Active association exposes shared content");
            require(memory(recall(engine),privateId)==null,"Private memory must stay outside shared recall");
            require(memory(taskRecall(engine,ALPHA),id)!=null,"Task recall includes current linked content");
            call(engine,"task_update",obj(),true);

            status(engine,ALPHA,"done");
            status(engine,BETA,"paused");
            require(memory(recall(engine),id)!=null,"One paused association keeps the memory current");
            status(engine,BETA,"done");
            require(memory(recall(engine),id)==null,"All associated tasks done hides current recall");
            require(memory(taskRecall(engine,ALPHA),id)==null,"Completed associations also hide task recall");
            JSONObject history=listed(engine,id);
            require(history.optBoolean("task_inactive")&&!history.optBoolean("shadowed")&&
                history.getString("text").equals("Synthetic shared record"),"Owner history retains original content");
            require(engine.tasks.run("cloudTasks",obj()).getJSONArray("links").length()==2,"Task links remain recorded");
            JSONObject cloud=memory(engine.run("cloudRead",obj()).getJSONArray("records"),id);
            require(cloud.optBoolean("task_inactive")&&cloud.has("text"),"Private Site projection gets the inactive marker");

            status(engine,ALPHA,"active");
            require(memory(recall(engine),id)!=null&&!listed(engine,id).optBoolean("task_inactive"),"Reopening restores current recall");
            require(!memory(engine.run("cloudRead",obj()).getJSONArray("records"),id).has("task_inactive"),
                "Only inactive records carry the projection marker");
            engine.run("start",obj("all_self",true));
            require(memory(recall(engine),privateId)!=null,"Existing all-self grant still works");
            call(engine,"task_recall",obj("task_id",ALPHA,"query",TOPIC),true);

            ordinaryCommit(engine,ordinaryRow(LATE));
            require(listed(engine,LATE).optBoolean("task_inactive")&&memory(recall(engine),LATE)==null,
                "Policy applies when ordinary memory arrives before its task and link");
            JSONObject edge=obj("id",LINK,"kind","link","task_id",LATE_TASK,"ref_id",LATE,"occurred_on",TODAY,
                "updated_at",Instant.now().toString());
            JSONArray links=engine.tasks.run("cloudTasks",obj()).getJSONArray("links").put(edge);
            require(engine.commitAssociations(obj("stamp",taskStamp(engine),"ordinaryStamp",
                engine.run("cloudStamp",obj()).getString("stamp"),"expected",0,"rev",1,"base",obj(),"rows",links))
                .getBoolean("ok"),"Late association is accepted as pending");
            require(memory(recall(engine),LATE)==null,"Pending link keeps the late memory out of recall");
            JSONArray taskRows=engine.tasks.run("cloudTasks",obj()).getJSONArray("rows");
            require(engine.tasks.run("cloudTaskcommit",obj("stamp",taskStamp(engine),"rev",1,"base",obj(),
                "rows",taskRows.put(header(LATE_TASK,"paused")))).getBoolean("ok"),"Late task arrives");
            require(memory(recall(engine),LATE)!=null,"Late associated paused task restores recall");
        }finally{engine.destroy();}

        status(engine,ALPHA,"done");
        localPolicyDenied(engine,id,1,"task_only");
        require(localPolicy(engine,id,1,"durable").getBoolean("ok"),"Owner can reset retention after tasks are done");
        JSONObject localReset=memory(state(engine).getJSONArray("rows"),id);
        require("durable".equals(localReset.getString("retention"))&&!CHANGE.equals(localReset.getString("change_id")),
            "Local durable reset is explicit with a new change ID");
        JSONObject beforeReset=state(engine);
        JSONArray reset=new JSONArray().put(policy(LATE,"task_only",CHANGE)).put(policy(id,"durable",RESET));
        byte[][] previous=new byte[1][];
        engine.history=bytes->previous[0]=bytes;
        Path obstructed=Files.createDirectory(root.resolve("saving.tmp"));
        try{
            try{
                commit(engine,beforeReset,reset);
                throw new AssertionError("Expected write failure");
            }catch(IOException expected){}
            require(beforeReset.toString().equals(state(engine).toString()),"Write failure changed in-memory state");
            require(beforeReset.getJSONArray("rows").toString().equals(state(engine(file,disk)).getJSONArray("rows").toString()),
                "Write failure changed durable state");
        }finally{Files.delete(obstructed);}
        require(commit(engine,beforeReset,reset),"Explicit durable reset");
        require(!listed(engine,id).optBoolean("task_inactive"),"Durable return visible with only completed tasks");
        Engine reopened=engine(file,disk);
        require(reset.toString().equals(state(reopened).getJSONArray("rows").toString()),"Durable reset survives process reload");
        require(!state(engine(file,disk)).getString("stamp").equals(state(reopened).getString("stamp")),
            "Process reload creates a fresh CAS stamp");

        Engine.Preview prior=engine.preview(previous[0].clone());
        char[] password="isolated-fixture-password".toCharArray();
        try{
            Engine copy=engine(root.resolve("copy.json"),new TestDisk());
            copy.restore(copy.previewArchive(engine.exportArchive(password),password));
            require(reset.toString().equals(state(copy).getJSONArray("rows").toString()),"Encrypted archive preserves explicit reset");
            require(!listed(copy,id).optBoolean("share"),"Restored memory defaults to private");
            ordinaryCommit(copy,ordinaryRow(COPY).put("recoveredFrom",id),obj("id",id,"deleted",true));
            JSONArray policies=state(copy).getJSONArray("rows");
            require("durable".equals(memory(policies,COPY).getString("retention"))&&memory(policies,id)!=null,
                "Restored copy inherits retention and original register survives");
        }finally{Arrays.fill(password,'\0');}

        require(commit(engine,state(engine),reset),"Same-value CAS still updates the stamp");
        try{
            engine.restore(prior);
            throw new AssertionError("Policy-only write must invalidate restore preview");
        }catch(IOException expected){}
        engine.restore(engine.preview(previous[0].clone()));
        require(reset.toString().equals(state(engine).getJSONArray("rows").toString()),"Local history restores policy state");
    }

    public static void main(String[] args)throws Exception{
        Path root=Files.createTempDirectory("shiyi-retention-check-");
        try{lifecycle(root);}
        finally{
            try(Stream<Path> paths=Files.walk(root)){
                for(Path path:paths.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.delete(path);
            }
        }
        System.out.println("PASS Android retention CAS, permissions, all-task lifecycle, late data, history and archive");
    }
}
