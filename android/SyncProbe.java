package app.shiyi.memory;

import java.io.*;
import org.json.JSONObject;

// Test-only adapter. AndroidKeyStore and WebView are exercised separately on device.
public class SyncProbe {
    public static void main(String[] args)throws Exception {
        Engine engine=new Engine(new File(args[0]));
        BufferedReader in=new BufferedReader(new InputStreamReader(System.in,"UTF-8"));
        PrintStream out=new PrintStream(System.out,true,"UTF-8");
        TaskStore tasks=new TaskStore(new TaskStore.Disk(){
            byte[] saved;
            public void save(byte[] data){saved=data;}
            public byte[] load(){return saved;}
        });
        byte[] archive=null;
        char[] password="only-fake-records".toCharArray();
        String line;
        while((line=in.readLine())!=null){
            JSONObject req=new JSONObject(line);
            String op=req.getString("op");
            if(op.equals("backup")){
                archive=engine.exportArchive(password);
                out.println("{}");
            }else if(op.equals("restore")){
                engine.restore(engine.previewArchive(archive,password));
                out.println("{}");
            }else if(op.equals("backupTasks")){
                archive=tasks.exportArchive(password);
                out.println("{}");
            }else if(op.equals("restoreTasks")){
                tasks.restore(tasks.preview(archive,password));
                out.println("{}");
            }else if(op.startsWith("cloudTask")||op.equals("taskSave")||op.equals("taskRemove")){
                out.println(tasks.run(op,req.getJSONObject("args")));
            }else out.println(engine.run(op,req.getJSONObject("args")));
        }
    }
}
