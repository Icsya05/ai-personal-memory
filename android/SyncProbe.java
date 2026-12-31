package app.shiyi.memory;

import java.io.*;
import java.nio.file.Files;
import java.nio.file.Path;
import org.json.JSONObject;

// Test-only adapter. AndroidKeyStore and WebView are exercised separately on device.
public class SyncProbe {
    public static void main(String[] args)throws Exception {
        Engine engine=new Engine(new File(args[0]));
        BufferedReader in=new BufferedReader(new InputStreamReader(System.in,"UTF-8"));
        PrintStream out=new PrintStream(System.out,true,"UTF-8");
        // Optional scratch-file storage for process restart tests. The default
        // remains in-memory for the existing browser/sync test.
        Path taskFile=args.length>1?new File(args[1]).toPath():null;
        TaskStore tasks=new TaskStore(new TaskStore.Disk(){
            byte[] saved;
            public void save(byte[] data)throws IOException{
                if(taskFile==null)saved=data;
                else Files.write(taskFile,data);
            }
            public byte[] load()throws IOException{
                return taskFile==null?saved:Files.exists(taskFile)?Files.readAllBytes(taskFile):null;
            }
        });
        engine.tasks=tasks;
        Path refFile=taskFile==null?null:taskFile.resolveSibling("references-fixture.json");
        ReferenceStore references=new ReferenceStore(new ReferenceStore.Disk(){
            byte[] saved;
            public byte[] load()throws IOException{return refFile==null?saved:Files.exists(refFile)?Files.readAllBytes(refFile):null;}
            public void save(byte[] data)throws IOException{if(refFile==null)saved=data;else Files.write(refFile,data);}
        });
        engine.references=references;

        byte[] archive=null;
        char[] password="only-fake-records".toCharArray();
        String line;
        try {
            while((line=in.readLine())!=null){
                JSONObject req=new JSONObject(line);
                try {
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
                    }else if(op.equals("cloudTasklinkcommit")){
                        out.println(engine.commitAssociations(req.getJSONObject("args")));
                    }else if(op.startsWith("cloudTask")||op.equals("taskSave")||op.equals("taskRemove")){
                        out.println(tasks.run(op,req.getJSONObject("args")));
                    }else out.println(engine.run(op,req.getJSONObject("args")));
                } catch (Exception e) {
                    if(taskFile==null)throw e;
                    out.println(new JSONObject().put("error",e.getMessage()));
                }
            }
        } finally {
            engine.destroy();
        }
    }
}
