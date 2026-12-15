package app.shiyi.memory;
import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.hardware.Camera;
import android.view.*;
import android.widget.Toast;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

@SuppressWarnings("deprecation")
public class ScanActivity extends Activity implements SurfaceHolder.Callback, Camera.PreviewCallback {
    Camera camera;
    boolean finished;
    public void onCreate(Bundle b){
        super.onCreate(b);
        SurfaceView v=new SurfaceView(this);setContentView(v);v.getHolder().addCallback(this);
        Toast.makeText(this,"对准电脑上拾忆的配对二维码",Toast.LENGTH_LONG).show();
    }
    public void surfaceCreated(SurfaceHolder holder){
        try{
            camera=Camera.open();
            Camera.Parameters p=camera.getParameters();
            if(p.getSupportedFocusModes().contains("continuous-picture")){
                p.setFocusMode("continuous-picture");camera.setParameters(p);
            }
            camera.setDisplayOrientation(90);camera.setPreviewDisplay(holder);
            camera.setOneShotPreviewCallback(this);camera.startPreview();
        }catch(Exception e){Toast.makeText(this,"可改用粘贴配对码",Toast.LENGTH_LONG).show();finish();}
    }
    public void onPreviewFrame(byte[] data,Camera c){
        if(finished||camera==null)return;
        try{
            Camera.Size s=c.getParameters().getPreviewSize();
            PlanarYUVLuminanceSource src=new PlanarYUVLuminanceSource(data,s.width,s.height,0,0,s.width,s.height,false);
            String code=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(src))).getText();
            if(code.startsWith("https://")&&code.length()<300&&code.contains("|")){
                finished=true;setResult(RESULT_OK,new Intent().putExtra("code",code));finish();return;
            }
        }catch(Exception ignored){}
        getWindow().getDecorView().postDelayed(()->{if(camera!=null)camera.setOneShotPreviewCallback(this);},200);
    }
    public void surfaceChanged(SurfaceHolder h,int f,int w,int height){}
    public void surfaceDestroyed(SurfaceHolder h){release();}
    void release(){if(camera!=null){camera.setPreviewCallback(null);camera.release();camera=null;}}
    protected void onPause(){release();super.onPause();}
}
