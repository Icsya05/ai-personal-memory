package app.shiyi.memory;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.interfaces.ECPublicKey;
import java.security.spec.X509EncodedKeySpec;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.ECParameterSpec;
import java.util.*;
import java.util.concurrent.FutureTask;
import java.util.regex.*;
import javax.net.ssl.HttpsURLConnection;
import org.json.*;

/** Public release discovery; signing key and exact artifact digest are the trust boundary. */
final class Updates {
    static final String REPO="Icsya05/ai-personal-memory";
    static final String API="https://api.github.com/repos/"+REPO+"/releases?per_page=30";
    static final String MANIFEST="shiyi-update.json";
    static final int MAX_MANIFEST=32768, MAX_META=1048576;
    static final long MAX_ASSET=512L*1024*1024;
    static final Pattern VERSION=Pattern.compile("(0|[1-9][0-9]{0,5})\\.(0|[1-9][0-9]{0,5})\\.(0|[1-9][0-9]{0,5})(?:-preview\\.([1-9][0-9]{0,5}))?");
    static final Pattern NAME=Pattern.compile("[A-Za-z0-9][A-Za-z0-9_-]{0,100}(?:\\.[A-Za-z0-9_-]{1,32})*");
    private final Activity activity;
    private final File directory;
    private final String current;
    private final long code;
    private final PublicKey key;
    private Asset pending;

    Updates(Activity a) throws Exception {
        activity=a;
        directory=new File(a.getFilesDir(),"updates");
        PackageInfo p=a.getPackageManager().getPackageInfo(a.getPackageName(),0);
        current=p.versionName;code=Build.VERSION.SDK_INT>=28?p.getLongVersionCode():p.versionCode;
        PublicKey k=null;
        try(InputStream in=a.getAssets().open("update-config.json")){
            JSONObject config=new JSONObject(new String(bounded(in,MAX_MANIFEST),StandardCharsets.UTF_8));
            if(current.equals(config.getString("version")))k= publicKey(Base64.getDecoder().decode(config.getString("public_key_spki")));
        }catch(Exception ignored){}
        key=k;
    }
    static PublicKey publicKey(byte[] der)throws Exception{
        PublicKey k=KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(der));
        if(!(k instanceof ECPublicKey))throw new GeneralSecurityException("Expected P-256");
        AlgorithmParameters params=AlgorithmParameters.getInstance("EC");
        params.init(new ECGenParameterSpec("secp256r1"));
        ECParameterSpec expected=params.getParameterSpec(ECParameterSpec.class),got=((ECPublicKey)k).getParams();
        if(!got.getCurve().equals(expected.getCurve())||!got.getGenerator().equals(expected.getGenerator())||!got.getOrder().equals(expected.getOrder())||got.getCofactor()!=expected.getCofactor())
            throw new GeneralSecurityException("Expected P-256");
        return k;
    }
    static int[] version(String value)throws IOException{
        Matcher m=VERSION.matcher(value);
        if(!m.matches())throw new IOException("Invalid version");
        return new int[]{Integer.parseInt(m.group(1)),Integer.parseInt(m.group(2)),Integer.parseInt(m.group(3)),m.group(4)==null?1:0,m.group(4)==null?0:Integer.parseInt(m.group(4))};
    }
    static int compare(int[] a,int[] b){for(int i=0;i<a.length;i++){if(a[i]!=b[i])return Integer.compare(a[i],b[i]);}return 0;}
    static String releaseUrl(String tag,String name)throws IOException{
        if(!tag.startsWith("v")||name.length()>128||!NAME.matcher(name).matches())throw new IOException("Invalid release address");
        version(tag.substring(1));return "https://github.com/"+REPO+"/releases/download/"+tag+"/"+name;
    }
    static boolean trusted(String url){
        try{
            URI u=new URI(url);
            if(!"https".equals(u.getScheme())||u.getRawUserInfo()!=null||u.getRawFragment()!=null||(u.getPort()!=-1&&u.getPort()!=443))return false;
            String host=u.getHost(),path=u.getRawPath();
            if("release-assets.githubusercontent.com".equals(host)||"objects.githubusercontent.com".equals(host))
                return path!=null&&path.startsWith("/")&&!path.startsWith("//");
            String prefix="/"+REPO+"/releases/download/";
            if(!"github.com".equals(host)||u.getRawQuery()!=null||path==null||!path.startsWith(prefix))return false;
            String[] parts=path.substring(prefix.length()).split("/",-1);
            return parts.length==2&&releaseUrl(parts[0],parts[1]).equals(url);
        }catch(Exception e){return false;}
    }
    static final class Asset {
        final String version,tag,name,digest;final long size,code;
        Asset(String v,String t,String n,String d,long s,long c){version=v;tag=t;name=n;digest=d;size=s;code=c;}
    }
    static long integer(JSONObject o,String field)throws Exception{
        Object v=o.get(field);
        if(!(v instanceof Integer)&&!(v instanceof Long))throw new IOException("Invalid integer");
        return ((Number)v).longValue();
    }
    static String field(JSONObject obj,String name)throws Exception{
        Object v=obj.get(name);if(!(v instanceof String))throw new IOException("Invalid string");return (String)v;
    }
    static Asset verify(byte[] envelope,PublicKey key,String current,long installedCode)throws Exception{
        if(envelope.length==0||envelope.length>MAX_MANIFEST||key==null)throw new IOException("Untrusted manifest");
        JSONObject outer=new JSONObject(new String(envelope,StandardCharsets.UTF_8));
        if(outer.length()!=2)throw new IOException("Invalid envelope");
        byte[] payload=Base64.getDecoder().decode(field(outer,"payload"));
        byte[] sig=Base64.getDecoder().decode(field(outer,"signature"));
        if(!Base64.getEncoder().encodeToString(payload).equals(field(outer,"payload"))||!Base64.getEncoder().encodeToString(sig).equals(field(outer,"signature")))throw new IOException("Invalid encoding");
        java.security.Signature verifier=java.security.Signature.getInstance("SHA256withECDSA");
        verifier.initVerify(key);verifier.update(payload);
        if(!verifier.verify(sig))throw new GeneralSecurityException("Invalid release signature");
        JSONObject m=new JSONObject(new String(payload,StandardCharsets.UTF_8));
        if(m.length()!=5||integer(m,"schema")!=1||!REPO.equals(field(m,"repo")))throw new IOException("Invalid repository");
        String v=field(m,"version"),t=field(m,"tag");
        int[] before=version(current),after=version(v);
        if(compare(after,before)<=0||(before[3]==1&&after[3]==0)||!("v"+v).equals(t))throw new IOException("Ineligible release");
        JSONObject assets=m.getJSONObject("assets"),a=assets.getJSONObject("android");
        if(assets.length()>(assets.has("windows")?2:1)||a.length()!=4)throw new IOException("Invalid assets");
        String name=field(a,"name"),digest=field(a,"sha256");
        long size=integer(a,"bytes"),code=integer(a,"version_code");
        if(name.length()>128||!NAME.matcher(name).matches()||!name.endsWith(".apk")||!digest.matches("[a-f0-9]{64}")||size<=0||size>MAX_ASSET||code<=installedCode||code>2100000000L)throw new IOException("Invalid asset");
        return new Asset(v,t,name,digest,size,code);
    }
    static byte[] bounded(InputStream in,int cap)throws IOException{
        ByteArrayOutputStream out=new ByteArrayOutputStream();byte[] b=new byte[8192];int n;
        while((n=in.read(b))!=-1){if(out.size()+n>cap)throw new IOException("Response too large");out.write(b,0,n);}return out.toByteArray();
    }
    static HttpsURLConnection open(String url)throws Exception{
        if(!API.equals(url)&&!trusted(url))throw new IOException("Untrusted URL");
        for(int i=0;i<=4;i++){
            HttpsURLConnection h=(HttpsURLConnection)new URL(url).openConnection();
            h.setInstanceFollowRedirects(false);h.setConnectTimeout(30000);h.setReadTimeout(30000);
            h.setRequestProperty("User-Agent","Shiyi-Updater/1");h.setRequestProperty("Accept-Encoding","identity");
            h.setRequestProperty("Accept",API.equals(url)?"application/vnd.github+json":"application/octet-stream");
            int status=h.getResponseCode();
            if(status>=300&&status<400){
                String next=h.getHeaderField("Location");h.disconnect();
                if(next==null||!trusted(next))throw new IOException("Untrusted redirect");url=next;continue;
            }
            if(status!=200){h.disconnect();throw new IOException("GitHub HTTP "+status);}
            return h;
        }throw new IOException("Too many redirects");
    }
    static byte[] read(String url,int limit)throws Exception{
        HttpsURLConnection c=open(url);try(InputStream in=c.getInputStream()){return bounded(in,limit);}finally{c.disconnect();}
    }
    Asset discover()throws Exception{
        JSONArray rows=new JSONArray(new String(read(API,MAX_META),StandardCharsets.UTF_8));
        int[] original=version(current),best=original;String chosen=null;
        for(int i=0;i<Math.min(rows.length(),30);i++){
            try{
                JSONObject row=rows.getJSONObject(i);String tag=field(row,"tag_name");
                if(!tag.startsWith("v")||row.getBoolean("draft"))continue;
                int[] after=version(tag.substring(1));
                if(compare(after,best)<=0||(original[3]==1&&after[3]==0)||row.getBoolean("prerelease")==(after[3]==1))continue;
                JSONArray items=row.getJSONArray("assets");
                for(int j=0;j<items.length();j++){JSONObject a=items.getJSONObject(j);
                    if(MANIFEST.equals(field(a,"name"))&&releaseUrl(tag,MANIFEST).equals(field(a,"browser_download_url"))){best=after;chosen=tag;break;}}
            }catch(Exception ignored){}
        }
        if(chosen==null)return null;
        Asset a=verify(read(releaseUrl(chosen,MANIFEST),MAX_MANIFEST),key,current,code);
        if(!chosen.equals(a.tag))throw new IOException("Wrong release tag");
        return a;
    }
    static String hex(byte[] b){StringBuilder sb=new StringBuilder();for(byte x:b)sb.append(String.format(Locale.ROOT,"%02x",x&255));return sb.toString();}
    File download(Asset a)throws Exception{
        if(!directory.isDirectory()&&!directory.mkdirs())throw new IOException("Cannot create update folder");
        File partial=File.createTempFile("shiyi-update-",".partial",directory);
        File complete=new File(directory,partial.getName().replace(".partial",".apk"));
        HttpsURLConnection c=null;
        try{
            c=open(releaseUrl(a.tag,a.name));long total=0,deadline=android.os.SystemClock.elapsedRealtime()+900000;
            MessageDigest digest=MessageDigest.getInstance("SHA-256");
            try(InputStream in=c.getInputStream();FileOutputStream out=new FileOutputStream(partial)){
                byte[] b=new byte[131072];int n;
                while((n=in.read(b,0,(int)Math.min(b.length,a.size-total+1)))!=-1){
                    if(android.os.SystemClock.elapsedRealtime()>deadline||(total+=n)>a.size)throw new IOException("Download limit");
                    digest.update(b,0,n);out.write(b,0,n);
                }
            }
            if(total!=a.size||!hex(digest.digest()).equals(a.digest)||complete.exists()||!partial.renameTo(complete))throw new IOException("Download verification failed");
            try{verifyPackage(complete,a);}catch(Exception e){complete.delete();throw e;}
            return complete;
        }finally{if(c!=null)c.disconnect();if(partial.exists())partial.delete();}
    }
    static Set<String> signatures(PackageInfo p){
        Signature[] signatures=Build.VERSION.SDK_INT>=28?(p.signingInfo==null?null:p.signingInfo.getApkContentsSigners()):p.signatures;
        Set<String> result=new HashSet<>();
        if(signatures!=null)for(Signature s:signatures)result.add(Base64.getEncoder().encodeToString(s.toByteArray()));
        return result;
    }
    void verifyPackage(File apk,Asset a)throws Exception{
        PackageManager pm=activity.getPackageManager();
        int flags=Build.VERSION.SDK_INT>=28?PackageManager.GET_SIGNING_CERTIFICATES:PackageManager.GET_SIGNATURES;
        PackageInfo old=pm.getPackageInfo(activity.getPackageName(),flags),next=pm.getPackageArchiveInfo(apk.getAbsolutePath(),flags);
        if(next==null||!old.packageName.equals(next.packageName)||!a.version.equals(next.versionName)||(Build.VERSION.SDK_INT>=28?next.getLongVersionCode():next.versionCode)!=a.code||signatures(old).isEmpty()||!signatures(old).equals(signatures(next)))throw new IOException("Package identity mismatch");
    }
    JSONObject info()throws Exception{
        String dismissed=activity.getSharedPreferences("shiyi_update_notice",Activity.MODE_PRIVATE).getString("dismissed_version","");
        return Engine.obj("current",current,"enabled",key!=null,"available",pending==null?JSONObject.NULL:pending.version,
                "size",pending==null?0:pending.size,"notice",key!=null&&pending!=null&&!pending.version.equals(dismissed));
    }
    JSONObject dispatch(String op,JSONObject input)throws Exception{
        if("updateInfo".equals(op)&&input.length()==0)return info();
        if(key==null)throw new IOException("当前版本没有更新签名公钥");
        if("updateCheck".equals(op)&&input.length()==0){pending=null;pending=discover();return info();}
        if(input.length()!=1||pending==null||!pending.version.equals(field(input,"version")))throw new IOException("先检查并确认新版");
        if("updateDismiss".equals(op)){
            activity.getSharedPreferences("shiyi_update_notice",Activity.MODE_PRIVATE).edit().putString("dismissed_version",pending.version).apply();
            return info();
        }
        if(!"updateInstall".equals(op))throw new IOException("未知更新操作");
        if(!activity.getPackageManager().canRequestPackageInstalls()){
            FutureTask<JSONObject> permission=new FutureTask<>(()->{
                activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+activity.getPackageName())));
                return Engine.obj("permission_required",true);
            });activity.runOnUiThread(permission);return permission.get();
        }
        File file=download(pending);
        FutureTask<JSONObject> action=new FutureTask<>(()->{
            if(activity.isDestroyed()||activity.isFinishing())throw new IOException("应用已关闭");
            Uri u=new Uri.Builder().scheme("content").authority(activity.getPackageName()+".updates").appendPath(file.getName()).build();
            Intent i=new Intent(Intent.ACTION_VIEW).setDataAndType(u,"application/vnd.android.package-archive").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            activity.startActivity(i);return Engine.obj("launched",true);
        });activity.runOnUiThread(action);return action.get();
    }
}
