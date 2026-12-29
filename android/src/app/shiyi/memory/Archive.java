package app.shiyi.memory;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Arrays;
import javax.crypto.*;
import javax.crypto.spec.*;

final class Archive {
    static final int MAX=32*1024*1024;
    private static final byte[] MAGIC="SHIYI-A1".getBytes(StandardCharsets.US_ASCII);

    private static SecretKey key(char[] password,byte[] header)throws Exception{
        if(password.length<10||password.length>256)throw new IOException("请输入至少十个字符的备份密码");
        PBEKeySpec spec=new PBEKeySpec(password,Arrays.copyOfRange(header,8,24),600000,256);
        try{
            byte[] value=SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
            try{return new SecretKeySpec(value,"AES");}finally{Arrays.fill(value,(byte)0);}
        }finally{spec.clearPassword();}
    }

    static byte[] combine(byte[] header,byte[] body){
        byte[] joined=Arrays.copyOf(header,header.length+body.length);
        System.arraycopy(body,0,joined,header.length,body.length);
        return joined;
    }

    static byte[] pack(byte[] clear,char[] password)throws Exception{
        if(clear.length>MAX)throw new IOException("手机备份超过 32 MiB，未写入");
        byte[] header=new byte[36];
        new SecureRandom().nextBytes(header);
        System.arraycopy(MAGIC,0,header,0,MAGIC.length);
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key(password,header),new GCMParameterSpec(128,header,24,12));
        cipher.updateAAD(header);
        return combine(header,cipher.doFinal(clear));
    }

    static byte[] unpack(byte[] input,char[] password)throws Exception{
        if(input.length<=52||input.length>MAX+52||!Arrays.equals(MAGIC,Arrays.copyOf(input,8)))
            throw new IOException("请选择安卓拾忆导出的加密备份");
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(password,input),new GCMParameterSpec(128,input,24,12));
        cipher.updateAAD(input,0,36);
        try{return cipher.doFinal(input,36,input.length-36);}
        catch(BadPaddingException e){throw new IOException("密码不正确或备份损坏，手机库未更改");}
    }
}
