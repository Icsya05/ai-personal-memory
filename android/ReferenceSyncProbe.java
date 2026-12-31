package app.shiyi.memory;
import org.json.*;
import java.io.*;
import java.nio.file.*;
/** JVM-only scratch reference disk adapter for real shared-browser acceptance. */
public final class ReferenceSyncProbe{
 public static void main(String[] args)throws Exception{
  Path path=Paths.get(args[0]);
  ReferenceStore store=new ReferenceStore(new ReferenceStore.Disk(){
    public byte[] load()throws IOException{return Files.exists(path)?Files.readAllBytes(path):null;}
    public void save(byte[] bytes)throws IOException{Files.write(path,bytes);}
  });
  BufferedReader in=new BufferedReader(new InputStreamReader(System.in,"UTF-8"));
  PrintStream out=new PrintStream(System.out,true,"UTF-8");
  String line;
  while((line=in.readLine())!=null){
    try{JSONObject req=new JSONObject(line);out.println(store.run(req.getString("op"),req.getJSONObject("args")));}
    catch(Exception e){out.println(Engine.obj("error",e.getMessage()));}
  }
 }
}
