package app.shiyi.memory;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.text.Normalizer;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.regex.*;
import java.util.zip.*;
import org.json.JSONObject;
import okhttp3.*;

/** Explicit owner-requested HTTPS downloads. No native session/cookies or file execution. */
final class MaterialFiles {
    static final long MAX_FILE=256L*1024*1024, MAX_EXPANDED=512L*1024*1024;
    static final int MAX_ENTRIES=1000;
    static final Set<String> SUFFIXES=new HashSet<>(Arrays.asList(".pdf",".txt",".md",".zip",".docx",".xlsx",".pptx",".epub",".csv",".png",".jpg",".jpeg",".webp",".rar",".7z",".tar",".gz"));
    interface Transport {Reply open(String url,long remainingMs)throws Exception;}
    static final class Reply implements AutoCloseable {
        final int status;final String location;final long length;final String encoding;final InputStream stream;final Closeable owner;
        Reply(int status,String location,long length,String encoding,InputStream stream,Closeable owner){
            this.status=status;this.location=location;this.length=length;this.encoding=encoding;this.stream=stream;this.owner=owner;
        }
        public void close()throws IOException{try{if(stream!=null)stream.close();}finally{if(owner!=null)owner.close();}}
    }
    static final class Result {
        final File file;final String hash,name;final boolean canExtract;
        Result(File file,String hash,String name)throws IOException{this.file=file;this.hash=hash;this.name=name;this.canExtract=isZip(file);}
    }
    final File root,objects,refs; final Transport transport;
    MaterialFiles(File root,Transport transport)throws IOException {
        this.root=directory(root);this.objects=directory(new File(root,"objects"));
        this.refs=directory(new File(root,"refs"));this.transport=transport;
    }
    static File directory(File dir)throws IOException{
        if(Files.isSymbolicLink(dir.toPath())||(!dir.isDirectory()&&!dir.mkdirs()))throw new IOException("本地资料缓存不可用");
        return dir;
    }
    static String hash(byte[] bytes)throws Exception{return hex(MessageDigest.getInstance("SHA-256").digest(bytes));}
    static String hex(byte[] bytes){StringBuilder out=new StringBuilder();for(byte b:bytes)out.append(String.format(Locale.ROOT,"%02x",b&255));return out.toString();}
    static String fileHash(File f)throws Exception{
        if(Files.isSymbolicLink(f.toPath())||!f.isFile()||f.length()>MAX_FILE)throw new IOException("本地文件无效");
        try(InputStream in=new FileInputStream(f)){return streamHash(in,MAX_FILE);}
    }
    static String streamHash(InputStream in,long maximum)throws Exception{
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        long total=0;byte[] bytes=new byte[65536];int n;
        while((n=in.read(bytes))!=-1){
            total+=n;
            if(total>maximum||Thread.currentThread().isInterrupted())throw new IOException("文件过大或操作已取消");
            digest.update(bytes,0,n);
        }
        return hex(digest.digest());
    }
    static void copyBounded(InputStream in,OutputStream out,long maximum)throws IOException{
        long total=0;byte[] bytes=new byte[65536];int n;
        while((n=in.read(bytes))!=-1){
            total+=n;
            if(total>maximum||Thread.currentThread().isInterrupted())throw new IOException("文件过大或操作已取消");
            out.write(bytes,0,n);
        }
    }
    static void publicAddress(InetAddress ip)throws IOException{
        if(ip.isAnyLocalAddress()||ip.isLoopbackAddress()||ip.isLinkLocalAddress()||ip.isSiteLocalAddress()||ip.isMulticastAddress())
            throw new IOException("下载地址不能指向内网或本机");
        byte[] b=ip.getAddress();int a=b[0]&255,c=b[1]&255,d=b[2]&255;
        if(b.length==4){
            if(a==0||a==10||a==127||a>=224||(a==100&&c>=64&&c<=127)||(a==169&&c==254)||
               (a==172&&c>=16&&c<=31)||(a==192&&(c==168||c==0||(c==88&&d==99)))||
               (a==198&&(c==18||c==19||(c==51&&d==100)))||(a==203&&c==0&&d==113))
                throw new IOException("下载地址不能指向非公网");
        }else if(b.length==16){
            // Conservative public IPv6 only; reject mapped/NAT64/tunnel/documentation ranges.
            if((a&0xe0)!=0x20||(a==0x20&&c==0x02)||(a==0x20&&c==0x01&&(d<=1||(d==0x0d&&(b[3]&255)==0xb8)))||
                (a==0x3f&&c==0xff))throw new IOException("下载地址不能指向非公网");
        }else throw new IOException("无效网络地址");
    }
    static HttpUrl url(String text)throws IOException{
        if(text==null||text.isEmpty()||text.length()>1000||!text.regionMatches(true,0,"https://",0,8)||
           Pattern.compile("[\\x00-\\x20\\x7f\\\\]").matcher(text).find())throw new IOException("请使用直接 HTTPS 下载地址");
        HttpUrl u=HttpUrl.parse(text);
        if(u==null||!"https".equals(u.scheme())||u.port()!=443||!u.username().isEmpty()||!u.password().isEmpty())
            throw new IOException("下载地址不能含登录信息");
        String host=u.host().toLowerCase(Locale.ROOT);
        if((!host.contains(".")&&!host.contains(":"))||host.endsWith(".localhost")||host.endsWith(".local")||host.endsWith(".internal")||host.endsWith(".onion"))
            throw new IOException("请使用公网下载地址");
        if(host.matches("[0-9.]+")||host.contains(":"))publicAddress(InetAddress.getByName(host));
        return u;
    }
    static Transport httpsTransport(){
        // OkHttp makes the socket connection directly to each vetted DNS address;
        // its normal trust manager and hostname verifier retain certificate/SNI checks.
        OkHttpClient client=new OkHttpClient.Builder().dns(host->{
            List<InetAddress> found=Dns.SYSTEM.lookup(host);
            try{if(found.isEmpty())throw new IOException("没有可用地址");for(InetAddress ip:found)publicAddress(ip);}
            catch(IOException e){UnknownHostException fail=new UnknownHostException("拒绝非公网下载地址");fail.initCause(e);throw fail;}
            return found;
        }).proxy(Proxy.NO_PROXY).cookieJar(CookieJar.NO_COOKIES).followRedirects(false).followSslRedirects(false)
          .protocols(Collections.singletonList(Protocol.HTTP_1_1)).connectionPool(new ConnectionPool(0,1,TimeUnit.SECONDS))
          .connectTimeout(15,TimeUnit.SECONDS).readTimeout(15,TimeUnit.SECONDS).callTimeout(120,TimeUnit.SECONDS).build();
        return (address,remaining)->{
            Call call=client.newCall(new Request.Builder().url(address).header("Accept-Encoding","identity").header("Connection","close").header("User-Agent","Shiyi-FileReference/1").get().build());
            call.timeout().timeout(remaining,TimeUnit.MILLISECONDS);
            Response response=call.execute();ResponseBody body=response.body();
            return new Reply(response.code(),response.header("Location"),body==null?-1:body.contentLength(),
                response.header("Content-Encoding","identity"),body==null?new ByteArrayInputStream(new byte[0]):body.byteStream(),response::close);
        };
    }
    static String[] versionAndHash(String edition)throws IOException{
        if(edition==null)edition="";
        if(edition.length()>80)throw new IOException("资料版本过长");
        Matcher m=Pattern.compile("(?:^|\\s)sha256:([a-fA-F0-9]{64})$",Pattern.CASE_INSENSITIVE).matcher(edition);
        if(m.find())return new String[]{edition.substring(0,m.start()).trim(),m.group(1).toLowerCase(Locale.ROOT)};
        if(edition.toLowerCase(Locale.ROOT).contains("sha256:"))throw new IOException("SHA-256 应为64位十六进制");
        return new String[]{edition,""};
    }
    static String displayName(String title,HttpUrl url){
        String ext="";
        String path=url.encodedPath();int dot=path.lastIndexOf('.');
        if(dot>path.lastIndexOf('/'))ext=path.substring(dot).toLowerCase(Locale.ROOT);
        String name=title==null?"资料":title;int t=name.lastIndexOf('.');
        String tx=t>=0?name.substring(t).toLowerCase(Locale.ROOT):"";
        if(!SUFFIXES.contains(ext))ext=SUFFIXES.contains(tx)?tx:".bin";
        if(SUFFIXES.contains(tx))name=name.substring(0,t);
        name=name.replaceAll("[<>:\"/\\\\|?*\\x00-\\x1f\\x7f]+","_").replaceAll("^[ .]+|[ .]+$","");
        if(name.isEmpty())name="资料";if(name.length()>70)name=name.substring(0,70);
        return name+ext;
    }
    static void publish(File from,File to)throws IOException{
        if(Files.isSymbolicLink(to.toPath()))throw new IOException("非法本地缓存");
        try{Files.move(from.toPath(),to.toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);}
        catch(AtomicMoveNotSupportedException e){Files.move(from.toPath(),to.toPath(),StandardCopyOption.REPLACE_EXISTING);}
    }
    void writeRef(File ref,String digest,long size)throws Exception{
        File tmp=File.createTempFile(".shiyi-ref-",".tmp",refs);
        try{
            JSONObject j=new JSONObject().put("sha256",digest).put("bytes",size);
            try(FileOutputStream out=new FileOutputStream(tmp)){out.write(j.toString().getBytes(StandardCharsets.UTF_8));out.getFD().sync();}
            publish(tmp,ref);
        }finally{if(tmp.exists())tmp.delete();}
    }
    Result result(File f,String digest,String title,HttpUrl address)throws Exception{
        if(!digest.matches("[a-f0-9]{64}")||!fileHash(f).equals(digest))throw new IOException("本地校验失败");
        return new Result(f,digest,displayName(title,address));
    }
    Result download(String reference,String edition,String title)throws Exception{
        HttpUrl original=url(reference);
        String[] settings=versionAndHash(edition);String expected=settings[1];
        String key=hash((reference+"\0"+settings[0]+"\0"+expected).getBytes(StandardCharsets.UTF_8));
        File ref=new File(refs,key+".json");
        try{
            if(!Files.isSymbolicLink(ref.toPath())&&ref.isFile()&&ref.length()<=2048){
                JSONObject obj=new JSONObject(new String(Files.readAllBytes(ref.toPath()),StandardCharsets.UTF_8));
                String digest=obj.getString("sha256");
                if(digest.matches("[a-f0-9]{64}")&&(expected.isEmpty()||expected.equals(digest)))
                    return result(new File(objects,digest),digest,title,original);
            }
        }catch(Exception ignored){}
        HttpUrl target=original;
        long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(120);
        for(int redirect=0;redirect<4;redirect++){
            long ms=TimeUnit.NANOSECONDS.toMillis(deadline-System.nanoTime());
            if(ms<1)throw new IOException("下载超时");
            try(Reply resp=transport.open(target.toString(),ms)){
                if(Arrays.asList(301,302,303,307,308).contains(resp.status)){
                    if(redirect==3||resp.location==null)throw new IOException("下载重定向过多");
                    HttpUrl next=target.resolve(resp.location);if(next==null)throw new IOException("下载地址已失效");
                    target=url(next.toString());continue;
                }
                if(resp.status!=200||resp.stream==null)throw new IOException("下载地址未返回文件");
                if(resp.length>MAX_FILE||(!"identity".equalsIgnoreCase(resp.encoding)&&!"".equals(resp.encoding)))throw new IOException("文件过大或不支持的传输");
                File tmp=File.createTempFile(".shiyi-download-",".tmp",objects);
                try{
                    MessageDigest md=MessageDigest.getInstance("SHA-256");long size=0;
                    try(FileOutputStream sink=new FileOutputStream(tmp)){
                        byte[] b=new byte[65536];int n;
                        while((n=resp.stream.read(b))!=-1){
                            if(System.nanoTime()>deadline||Thread.currentThread().isInterrupted())throw new IOException("下载中止");
                            size+=n;if(size>MAX_FILE)throw new IOException("文件超过下载上限");md.update(b,0,n);sink.write(b,0,n);
                        }
                        sink.getFD().sync();
                    }
                    if(resp.length>=0&&size!=resp.length)throw new IOException("下载不完整");
                    String digest=hex(md.digest());
                    if(!expected.isEmpty()&&!expected.equals(digest))throw new IOException("文件 SHA-256 校验失败");
                    File dest=new File(objects,digest);
                    boolean reuse=false;try{reuse=fileHash(dest).equals(digest);}catch(Exception ignored){}
                    if(!reuse)publish(tmp,dest);
                    writeRef(ref,digest,size);
                    return result(dest,digest,title,original);
                }finally{if(tmp.exists())tmp.delete();}
            }
        }
        throw new IOException("下载重定向过多");
    }
    static boolean isZip(File f){try(ZipFile z=new ZipFile(f)){return true;}catch(IOException e){return false;}}
    File extract(Result r)throws Exception{
        if(!r.canExtract||!r.hash.equals(fileHash(r.file)))throw new IOException("不是有效 ZIP 或本地校验失败");
        File parent=directory(new File(root,"unpacked")), out=new File(parent,r.hash);
        if(Files.isSymbolicLink(out.toPath()))throw new IOException("本地解压位置无效");
        if(out.isDirectory())return out;
        safeExtract(r.file,out);return out;
    }
    static long le(RandomAccessFile f,int n)throws IOException{long x=0;for(int i=0;i<n;i++)x|=((long)f.readUnsignedByte())<<(8*i);return x;}
    static void checkCentralDirectory(File file)throws IOException{
        try(RandomAccessFile f=new RandomAccessFile(file,"r")){
            long end=-1,len=f.length();if(len<22||len>MAX_FILE)throw new IOException("ZIP 格式无效");
            // Reject multi-disk and ZIP64; bounded local cache does not require ZIP64.
            for(long i=len-22;i>=Math.max(0,len-65557);i--){
                f.seek(i);if(le(f,4)==0x06054b50L){f.seek(i+20);if(i+22+le(f,2)==len){end=i;break;}}
            }
            if(end<0)throw new IOException("ZIP 目录无效");
            f.seek(end+4);long disk=le(f,2),centralDisk=le(f,2),onDisk=le(f,2),entries=le(f,2),size=le(f,4),offset=le(f,4);
            if(disk!=0||centralDisk!=0||onDisk!=entries||entries==65535||entries>MAX_ENTRIES||size==0xffffffffL||offset==0xffffffffL||offset+size>end)
                throw new IOException("不支持分卷、超大或损坏的 ZIP");
            f.seek(offset);
            for(int i=0;i<entries;i++){
                long pos=f.getFilePointer();if(pos+46>offset+size||le(f,4)!=0x02014b50L)throw new IOException("ZIP 目录无效");
                int made=(int)le(f,2);le(f,2);long flags=le(f,2);
                if((flags&1)!=0)throw new IOException("密码压缩包请使用可信解压应用");
                f.seek(pos+28);long name=le(f,2),extra=le(f,2),comment=le(f,2);le(f,2);le(f,2);long attr=le(f,4);
                int host=(made>>8)&255, mode=(int)((attr>>16)&0xffff),type=mode&0170000;
                if((host==3||host==19)&&type!=0&&type!=0100000&&type!=0040000)throw new IOException("压缩包含符号链接或特殊文件");
                long next=pos+46+name+extra+comment;if(next>offset+size)throw new IOException("ZIP 目录损坏");f.seek(next);
            }
            if(f.getFilePointer()!=offset+size)throw new IOException("ZIP 目录长度异常");
        }
    }
    static String canonicalPart(String s)throws IOException{
        String n=Normalizer.normalize(s,Normalizer.Form.NFKC);
        if(n.isEmpty()||n.equals(".")||n.equals("..")||n.endsWith(".")||n.endsWith(" ")||n.length()>200||
           Pattern.compile("[<>:\"/\\\\|?*\\x00-\\x1f\\x7f]").matcher(n).find()||
           n.split("\\.")[0].toUpperCase(Locale.ROOT).matches("CON|PRN|AUX|NUL|CLOCK\\$|COM[1-9]|LPT[1-9]"))throw new IOException("压缩包路径不安全");
        return n.toLowerCase(Locale.ROOT);
    }
    static String normalizedPath(String name)throws IOException{
        if(name.isEmpty()||name.length()>1024||name.startsWith("/")||name.contains("\\"))throw new IOException("压缩包路径不安全");
        String clean=name.endsWith("/")?name.substring(0,name.length()-1):name;
        String[] parts=clean.split("/",-1);
        if(parts.length>30)throw new IOException("压缩包层级过深");
        List<String> canonical=new ArrayList<>();for(String p:parts)canonical.add(canonicalPart(p));
        return String.join("/",canonical);
    }
    static void deleteStage(File stage)throws IOException{
        if(!stage.exists())return;
        Files.walkFileTree(stage.toPath(),new SimpleFileVisitor<Path>(){
            @Override public FileVisitResult visitFile(Path p,BasicFileAttributes a)throws IOException{Files.deleteIfExists(p);return FileVisitResult.CONTINUE;}
            @Override public FileVisitResult postVisitDirectory(Path p,IOException e)throws IOException{if(e!=null)throw e;Files.deleteIfExists(p);return FileVisitResult.CONTINUE;}
        });
    }
    static void safeExtract(File file,File out)throws Exception{
        if(out.exists()||Files.isSymbolicLink(out.toPath()))throw new IOException("解压位置已存在");
        checkCentralDirectory(file);
        Map<String,Boolean> seen=new HashMap<>();List<ZipEntry> entries=new ArrayList<>();long total=0;
        try(ZipFile z=new ZipFile(file)){
            Enumeration<? extends ZipEntry> all=z.entries();
            while(all.hasMoreElements()){
                ZipEntry e=all.nextElement();String key=normalizedPath(e.getName());
                if(seen.put(key,e.isDirectory())!=null||entries.size()>=MAX_ENTRIES||e.getSize()<0||e.getSize()>MAX_FILE)
                    throw new IOException("压缩包包含冲突、超限或无效成员");
                total+=e.getSize();if(total>MAX_EXPANDED)throw new IOException("压缩包解压后超过上限");entries.add(e);
            }
            for(String key:seen.keySet()){int slash=key.indexOf('/');while(slash>=0){if(Boolean.FALSE.equals(seen.get(key.substring(0,slash))))throw new IOException("文件和目录冲突");slash=key.indexOf('/',slash+1);}}
            File stage=Files.createTempDirectory(out.getParentFile().toPath(),".shiyi-extract-").toFile();long written=0;
            try{
                for(ZipEntry e:entries){
                    File target=new File(stage,e.getName());
                    if(!target.getCanonicalPath().startsWith(stage.getCanonicalPath()+File.separator))throw new IOException("压缩包路径越界");
                    if(e.isDirectory()){directory(target);continue;}
                    directory(target.getParentFile());
                    CRC32 crc=new CRC32();long size=0;
                    try(InputStream source=z.getInputStream(e);OutputStream sink=Files.newOutputStream(target.toPath(),StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE)){
                        byte[] b=new byte[65536];int n;while((n=source.read(b))!=-1){
                            size+=n;written+=n;if(size>MAX_FILE||size>e.getSize()||written>MAX_EXPANDED)throw new IOException("压缩包解压超过上限");
                            crc.update(b,0,n);sink.write(b,0,n);
                        }
                    }
                    if(size!=e.getSize()||crc.getValue()!=e.getCrc())throw new IOException("压缩包校验失败");
                }
                if(out.exists())throw new IOException("解压位置已存在");
                try{Files.move(stage.toPath(),out.toPath(),StandardCopyOption.ATOMIC_MOVE);}
                catch(AtomicMoveNotSupportedException e){Files.move(stage.toPath(),out.toPath());}
            }finally{deleteStage(stage);}
        }
    }
}
