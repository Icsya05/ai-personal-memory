package app.shiyi.memory;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.io.*;
import java.nio.file.*;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;

/** A single previous state, bound to this app installation. */
final class LocalHistory implements Engine.LocalHistory {
    private final File file;
    private final String alias;
    LocalHistory(File folder){this(folder,"previous.bin");}
    LocalHistory(File folder,String name){
        file=new File(folder,name);
        alias=name.equals("previous.bin")?"shiyi-restore-v1":name.equals("tasks.bin")?"shiyi-task-v1":
            name.equals("task-folders.bin")?"shiyi-task-folders-v1":"shiyi-cloud-v1";
    }
    boolean exists(){return file.isFile();}

    private SecretKey key(boolean create)throws Exception{
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        SecretKey key=(SecretKey)store.getKey(alias,null);
        if(key!=null)return key;
        if(!create)throw new IOException("本机还原点密钥不可用");
        KeyGenerator generator=KeyGenerator.getInstance("AES","AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).build());
        return generator.generateKey();
    }

    @Override public synchronized void save(byte[] previous)throws Exception{
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key(true));
        byte[] iv=cipher.getIV();
        if(iv.length!=12)throw new IOException("本机还原点无法写入");
        File tmp=new File(file.getParentFile(),file.getName()+".tmp");
        try{
            Files.write(tmp.toPath(),Archive.combine(iv,cipher.doFinal(previous)));
            Files.move(tmp.toPath(),file.toPath(),StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
        }finally{Arrays.fill(previous,(byte)0);}
    }

    synchronized byte[] read()throws Exception{
        if(!file.isFile())throw new IOException("暂无上一个版本");
        byte[] data=Files.readAllBytes(file.toPath());
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(false),new GCMParameterSpec(128,data,0,12));
        return cipher.doFinal(data,12,data.length-12);
    }
}
