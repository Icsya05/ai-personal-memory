package app.shiyi.memory;

import android.content.ContentResolver;
import android.content.Intent;
import android.content.UriPermission;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import java.io.*;
import java.util.*;

/** Local SAF only. Never derives a file path or requests broader storage permission. */
final class SafTaskMaterials implements TaskMaterialFolders.Trees {
    private static final String LOCAL="com.android.externalstorage.documents";
    private static final int MAX_CHILDREN=8192;
    private final ContentResolver resolver;
    SafTaskMaterials(ContentResolver resolver){this.resolver=resolver;}

    static Uri tree(String value)throws IOException{
        Uri uri=Uri.parse(value);
        if(!"content".equals(uri.getScheme())||!LOCAL.equals(uri.getAuthority())||
           !DocumentsContract.isTreeUri(uri)||uri.getPathSegments().size()!=2||
           uri.getQuery()!=null||uri.getFragment()!=null)throw new IOException("请选择设备本地的专用资料目录");
        String id=DocumentsContract.getTreeDocumentId(uri);
        String[] parts=id.split(":",2);
        if(parts.length!=2||!parts[0].matches("[a-zA-Z0-9_-]+")||parts[1].isEmpty()||
           parts[1].contains(":")||parts[1].contains("\\")||
           parts[1].matches("(?i)Android(?:/.*)?"))throw new IOException("请选择设备本地的专用资料目录");
        for(String name:parts[1].split("/",-1))
            if(name.isEmpty()||name.startsWith("."))throw new IOException("请选择可见的专用资料目录");
        return uri;
    }
    void retain(Uri uri,int flags)throws IOException{
        tree(uri.toString());
        int granted=flags&(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        if((granted&Intent.FLAG_GRANT_READ_URI_PERMISSION)==0)throw new IOException("系统未授予读取目录权限");
        try{resolver.takePersistableUriPermission(uri,granted);}
        catch(SecurityException e){throw new IOException("系统无法持久授权此目录");}
        if(!granted(uri.toString()))throw new IOException("系统目录读取授权不可用");
    }
    @Override public boolean granted(String value){
        try{
            Uri uri=tree(value);
            for(UriPermission perm:resolver.getPersistedUriPermissions())
                if(uri.equals(perm.getUri())&&perm.isReadPermission())return true;
        }catch(IOException|SecurityException ignored){}
        return false;
    }
    @Override public void release(String value){
        try{
            Uri uri=tree(value);
            for(UriPermission perm:resolver.getPersistedUriPermissions())if(uri.equals(perm.getUri())){
                int modes=(perm.isReadPermission()?Intent.FLAG_GRANT_READ_URI_PERMISSION:0)|
                          (perm.isWritePermission()?Intent.FLAG_GRANT_WRITE_URI_PERMISSION:0);
                if(modes!=0)resolver.releasePersistableUriPermission(uri,modes);
                return;
            }
        }catch(IOException|SecurityException ignored){}
    }
    @Override public Map<String,List<TaskMaterialFolders.Document>> find(String value,Set<String> names)throws Exception{
        if(!granted(value))throw new IOException("系统目录读取授权不可用");
        Uri tree=tree(value);
        String parent=DocumentsContract.getTreeDocumentId(tree);
        Uri children=DocumentsContract.buildChildDocumentsUriUsingTree(tree,parent);
        Map<String,List<TaskMaterialFolders.Document>> result=new HashMap<>();
        String[] columns={DocumentsContract.Document.COLUMN_DOCUMENT_ID,DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE,DocumentsContract.Document.COLUMN_FLAGS,DocumentsContract.Document.COLUMN_SIZE};
        try(Cursor files=resolver.query(children,columns,null,null,null)){
            if(files==null)throw new IOException("系统无法读取目录");
            // Get column indexes by name rather than assuming provider column order.
            int identifier=files.getColumnIndexOrThrow(columns[0]),display=files.getColumnIndexOrThrow(columns[1]);
            int type=files.getColumnIndexOrThrow(columns[2]),flags=files.getColumnIndexOrThrow(columns[3]);
            int size=files.getColumnIndexOrThrow(columns[4]),seen=0;
            while(files.moveToNext()){
                if(++seen>MAX_CHILDREN)throw new IOException("目录内容过多，请选择更小的专用目录");
                String name=files.getString(display);
                if(!names.contains(name))continue;
                String document=files.getString(identifier),mime=files.getString(type);
                long bytes=files.isNull(size)?-1:files.getLong(size);
                boolean direct=document!=null&&document.equals(parent+"/"+name);
                boolean regular=direct&&mime!=null&&!DocumentsContract.Document.MIME_TYPE_DIR.equals(mime)&&
                    !files.isNull(flags)&&(files.getLong(flags)&(DocumentsContract.Document.FLAG_VIRTUAL_DOCUMENT|
                        DocumentsContract.Document.FLAG_PARTIAL))==0&&bytes>=-1;
                Uri child=regular?DocumentsContract.buildDocumentUriUsingTree(tree,document):null;
                List<TaskMaterialFolders.Document> matches=result.computeIfAbsent(name,k->new ArrayList<>());
                if(matches.size()<2)matches.add(new TaskMaterialFolders.Document(bytes,
                    child==null?null:()->open(value,child)));
            }
        }
        return result;
    }
    private InputStream open(String tree,Uri child)throws Exception{
        if(!granted(tree))throw new IOException("系统目录读取授权不可用");
        ParcelFileDescriptor fd=resolver.openFileDescriptor(child,"r");
        if(fd==null)throw new IOException("系统无法打开文件");
        try{
            StructStat stat=Os.fstat(fd.getFileDescriptor());
            if(!OsConstants.S_ISREG(stat.st_mode)||stat.st_nlink!=1)
                throw new IOException("资料必须是单个常规文件");
            return new ParcelFileDescriptor.AutoCloseInputStream(fd);
        }catch(Exception e){fd.close();throw e;}
    }
}
