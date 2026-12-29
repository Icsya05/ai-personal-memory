package app.shiyi.memory;
import java.io.*;
import java.nio.file.*;
import java.net.InetAddress;
import java.util.*;
import java.util.zip.*;
public final class MaterialFileCheck {
    static void ok(boolean value,String why)throws Exception{if(!value)throw new Exception(why);}
    static byte[] zip(String name,byte[] data)throws Exception{
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        try(ZipOutputStream z=new ZipOutputStream(out)){z.putNextEntry(new ZipEntry(name));z.write(data);z.closeEntry();}
        return out.toByteArray();
    }
    static void reject(RunnableCheck fn)throws Exception{
        try{fn.run();throw new AssertionError("expected rejected");}
        catch(IOException|IllegalArgumentException expected){}
    }
    interface RunnableCheck {void run()throws Exception;}
    public static void main(String[] args)throws Exception{
        File root=Files.createTempDirectory("shiyi-material-fixture-").toFile();
        try{
            byte[] data=zip("chapter.txt","synthetic".getBytes("UTF-8"));
            int[] calls={0};String expected=MaterialFiles.hash(data);
            MaterialFiles store=new MaterialFiles(root,(url,remaining)->{
                calls[0]++;return new MaterialFiles.Reply(200,null,(long)data.length,"identity",new ByteArrayInputStream(data),null);
            });
            MaterialFiles.Result a=store.download("https://example.com/book.zip","v1 sha256:"+expected,"教材");
            MaterialFiles.Result b=store.download("https://example.com/book.zip","v1 sha256:"+expected,"教材");
            ok(a.file.equals(b.file)&&calls[0]==1,"repeat fetched");ok(a.hash.equals(expected)&&a.canExtract,"digest");
            File out=store.extract(a);
            ok(new String(Files.readAllBytes(new File(out,"chapter.txt").toPath()),"UTF-8").equals("synthetic"),"extraction");
            reject(()->MaterialFiles.url("https://127.0.0.1/book"));
            reject(()->MaterialFiles.url("https://user:pass@example.com/file"));
            reject(()->MaterialFiles.publicAddress(InetAddress.getByName("100.64.1.1")));
            reject(()->MaterialFiles.publicAddress(InetAddress.getByName("::1")));
            MaterialFiles.publicAddress(InetAddress.getByName("8.8.8.8"));
            reject(()->store.download("https://example.com/book.zip","sha256:"+"a".repeat(64),"wrong"));
            MaterialFiles redirected=new MaterialFiles(root,(url,remaining)->new MaterialFiles.Reply(302,"https://127.0.0.1/private",0L,"identity",new ByteArrayInputStream(new byte[0]),null));
            reject(()->redirected.download("https://example.com/redirect.zip","","redirect"));
            final byte[] bad=zip("../escaped.txt",new byte[]{1});
            File badFile=new File(root,"bad.zip");Files.write(badFile.toPath(),bad);
            reject(()->MaterialFiles.safeExtract(badFile,new File(root,"bad-out")));
            ok(!new File(root,"bad-out").exists()&&!new File(root,"escaped.txt").exists(),"path escaped");
            byte[] symlink=zip("link",new byte[]{1});
            for(int i=0;i+46<symlink.length;i++)if((symlink[i]&255)==0x50&&(symlink[i+1]&255)==0x4b&&(symlink[i+2]&255)==1&&(symlink[i+3]&255)==2){
                symlink[i+5]=3;int attr=0120777<<16;for(int k=0;k<4;k++)symlink[i+38+k]=(byte)(attr>>(8*k));break;
            }
            File l=new File(root,"link.zip");Files.write(l.toPath(),symlink);
            reject(()->MaterialFiles.safeExtract(l,new File(root,"link-out")));
            System.out.println("PASS Android Java candidate: cache/sha/URL/DNS/redirect/ZIP traversal/symlink");
        }finally{MaterialFiles.deleteStage(root);}
    }
}
