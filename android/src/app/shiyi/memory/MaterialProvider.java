package app.shiyi.memory;

import android.content.*;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;
import java.io.*;
import java.nio.file.Files;
import java.util.*;

/** Read-only transient URI grants for user-selected cached task files. */
public final class MaterialProvider extends ContentProvider {
    static final class Item {
        final File root,file;final String name,mime;
        Item(File root,File file,String name)throws IOException{
            this.root=root.getCanonicalFile();this.file=file.getCanonicalFile();
            if(!this.file.isFile()||Files.isSymbolicLink(file.toPath())||
                !this.file.getPath().startsWith(this.root.getPath()+File.separator))throw new IOException("本地文件不可用");
            this.name=name;
            int dot=name.lastIndexOf('.');String ext=dot>=0?name.substring(dot+1).toLowerCase(Locale.ROOT):"";
            String type=MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
            this.mime=type==null||!MaterialFiles.SUFFIXES.contains("."+ext)?"application/octet-stream":type;
        }
        File check()throws FileNotFoundException{
            try{File actual=file.getCanonicalFile();if(!actual.equals(file)||!actual.isFile()||!actual.getPath().startsWith(root.getPath()+File.separator)||Files.isSymbolicLink(file.toPath()))throw new IOException();}
            catch(IOException e){throw new FileNotFoundException("Cached material unavailable");}
            return file;
        }
        boolean openable(){return !mime.equals("application/octet-stream")&&!mime.equals("application/vnd.android.package-archive");}
    }
    private static final Map<String,Item> ITEMS=new LinkedHashMap<>();
    static synchronized String register(File root,File file,String name)throws IOException {
        String token=UUID.randomUUID().toString().replace("-","");
        ITEMS.put(token,new Item(root,file,name));
        while(ITEMS.size()>256)ITEMS.remove(ITEMS.keySet().iterator().next());
        return token;
    }
    static synchronized Item item(String token)throws FileNotFoundException{
        Item result=ITEMS.get(token);if(result==null)throw new FileNotFoundException("本地资料已失效，请重新打开");result.check();return result;
    }
    static Uri uri(Context context,String token){return new Uri.Builder().scheme("content").authority(context.getPackageName()+".material").appendPath(token).build();}
    static synchronized void clear(){ITEMS.clear();}
    private Item from(Uri uri)throws FileNotFoundException {
        if(uri.getPathSegments().size()!=1||!uri.getAuthority().equals(getContext().getPackageName()+".material"))throw new FileNotFoundException("Invalid material URI");
        return item(uri.getLastPathSegment());
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri uri){try{return from(uri).mime;}catch(FileNotFoundException e){return null;}}
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] selectionArgs,String sortOrder){
        try{
            Item i=from(uri);String[] cols=projection==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:projection;
            MatrixCursor c=new MatrixCursor(cols);Object[] row=new Object[cols.length];
            for(int n=0;n<cols.length;n++)row[n]=OpenableColumns.DISPLAY_NAME.equals(cols[n])?i.name:OpenableColumns.SIZE.equals(cols[n])?i.file.length():null;
            c.addRow(row);return c;
        }catch(FileNotFoundException e){return null;}
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode)throws FileNotFoundException{
        if(!"r".equals(mode))throw new FileNotFoundException("Read only");
        return ParcelFileDescriptor.open(from(uri).check(),ParcelFileDescriptor.MODE_READ_ONLY);
    }
    @Override public Uri insert(Uri uri,ContentValues values){throw new UnsupportedOperationException();}
    @Override public int update(Uri uri,ContentValues values,String selection,String[] args){throw new UnsupportedOperationException();}
    @Override public int delete(Uri uri,String selection,String[] args){throw new UnsupportedOperationException();}
}
