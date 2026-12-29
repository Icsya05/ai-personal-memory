package app.shiyi.memory;
import java.nio.file.*;
import java.security.PublicKey;
import java.util.Arrays;
public final class UpdateAcceptance {
    interface Action { void run()throws Exception; }
    static void refused(Action a)throws Exception{
        try{a.run();}catch(Exception expected){return;}throw new AssertionError("Accepted untrusted update");
    }
    public static void main(String[] args)throws Exception{
        PublicKey key=Updates.publicKey(Files.readAllBytes(Paths.get(args[0])));
        byte[] good=Files.readAllBytes(Paths.get(args[1])),bad=Files.readAllBytes(Paths.get(args[2]));
        Updates.Asset a=Updates.verify(good,key,"0.7.0-preview.8",12);
        if(!"Shiyi.apk".equals(a.name)||a.code!=13||a.size!=3)throw new AssertionError("Manifest field mismatch");
        refused(()->Updates.verify(bad,key,"0.7.0-preview.8",12));
        refused(()->Updates.verify(good,key,"0.6.0",11));
        refused(()->Updates.verify(good,key,"0.7.0-preview.9",12));
        refused(()->Updates.verify(good,key,"0.7.0-preview.8",13));
        if(!Updates.trusted(Updates.releaseUrl("v0.7.0-preview.9","Shiyi.apk")))throw new AssertionError("Allowed route refused");
        if(Updates.trusted("https://release-assets.githubusercontent.com.evil.invalid/x")||Updates.trusted("https://github.com/evil/repo/releases/download/v0.7.0/Shiyi.apk"))throw new AssertionError("Bad host accepted");
        System.out.println("PASS Android Java verified Python-signed manifest, tamper, stable/preview, downgrade, versionCode, URL allowlist");
    }
}
