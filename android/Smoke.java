package app.shiyi.memory;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import org.json.*;
public class Smoke {
 static JSONObject request(int port,String token,String name,JSONObject args)throws Exception{
    HttpURLConnection h=(HttpURLConnection)new URL("http://127.0.0.1:"+port+"/mcp").openConnection();
    h.setDoOutput(true);h.setRequestMethod("POST"); h.setRequestProperty("Authorization","Bearer "+token);
    JSONObject rpc=new JSONObject().put("jsonrpc","2.0").put("id",1).put("method",name).put("params",args);
    try(OutputStream out=h.getOutputStream()){out.write(rpc.toString().getBytes(StandardCharsets.UTF_8));}
    if(h.getResponseCode()!=200)return new JSONObject().put("http",h.getResponseCode());
    return new JSONObject(new String(h.getInputStream().readAllBytes(),StandardCharsets.UTF_8));
 }
 public static void main(String[] a)throws Exception{
    File f=new File(a[0],"test.json"); Engine e=new Engine(f);
    JSONObject n=new JSONObject().put("topic","阅读").put("text","喜欢散文").put("kind","preference");
    e.run("save",n);assert new Engine(f).run("list",new JSONObject()).getJSONArray("memories").length()==1;
    JSONObject server=e.run("start",new JSONObject().put("write",true));
    int p=server.getInt("port");String key=server.getString("token");
    try{
      assert request(p,"bad","tools/list",new JSONObject()).getInt("http")==401;
      assert request(p,key,"initialize",new JSONObject()).getJSONObject("result").has("capabilities");
      JSONObject query=new JSONObject().put("name","recall").put("arguments",new JSONObject().put("query","阅读"));
      assert !request(p,key,"tools/call",query).toString().contains("散文");
      JSONObject args=new JSONObject().put("name","remember").put("arguments",n.put("source_id","m-1").put("occurred_on","2026-12-01").put("subject","self"));
      assert request(p,key,"tools/call",args).toString().contains("created");
      request(p,key,"tools/call",args);
      assert e.run("list",new JSONObject()).getJSONArray("memories").length()==2;
      assert request(p,key,"tools/call",query).toString().contains("散文");
      assert request(p,key,"tools/call",args.put("arguments",n.put("subject","other"))).toString().contains("isError");
    }finally{e.destroy();}
    if(a.length>1){
       e.run("pair",new JSONObject().put("code",java.nio.file.Files.readString(new File(a[1]).toPath())));
       e.run("remoteSave",n.put("subject","self").put("source_id","q2"));
       assert e.run("remoteList",new JSONObject()).toString().contains("散文");
       assert e.run("remoteSearch",new JSONObject().put("query","阅读")).toString().contains("散文");
    }
    Engine prefs=new Engine(new File(a[0],"preferences.json"));
    JSONObject first=Engine.obj("topic","饮品","text","我喜欢红茶。","kind","preference","share",true,"occurred_on","2025-01-01");
    prefs.run("save",first);
    prefs.run("save",Engine.obj("topic","饮品","text","现在我不喜欢红茶了","kind","preference","share",true,"occurred_on","2025-02-01"));
    prefs.run("save",first);
    JSONArray history=prefs.run("list",new JSONObject()).getJSONArray("memories");
    assert history.length()==3 && history.getJSONObject(0).getBoolean("superseded");
    assert history.getJSONObject(2).getBoolean("superseded");
    JSONObject lookup=Engine.obj("method","tools/call","params",Engine.obj("name","recall","arguments",Engine.obj("query","饮品")));
    String found=prefs.rpc(lookup).toString();
    assert found.contains("不喜欢红茶")&&!found.contains("我喜欢红茶");
    Engine context=new Engine(new File(a[0],"preference-context.json"));
    context.run("start",Engine.obj("write",true));
    try {
      context.run("save",Engine.obj("topic","算法学习","text","二分查找每次排除一半","kind","experience","share",true));
      context.run("save",Engine.obj("topic","算法学习","text","我希望先讲动机再讲代码","kind","preference","share",true));
      context.run("save",Engine.obj("topic","旅游","text","先给景点照片","kind","preference","share",true));
      context.run("save",Engine.obj("topic","算法学习","text","私人偏好","kind","preference","share",false));
      JSONObject request=Engine.obj("method","tools/call","params",Engine.obj("name","recall",
          "arguments",Engine.obj("query","二分查找","task","explain")));
      String evidence=context.rpc(request).toString();
      assert evidence.contains("先讲动机")&&!evidence.contains("景点照片")&&!evidence.contains("私人偏好");
    } finally { context.destroy(); }
    JSONObject ice=Engine.obj("topic","饮品","text","平时要冰","kind","preference","share",true,"fact_key","drink.ice","occurred_on","2025-04-01");
    prefs.run("save",ice);
    prefs.run("save",ice.put("text","这周不加冰").put("valid_until","2099-04-30"));
    assert !prefs.rpc(lookup).toString().contains("平时要冰");
    Engine study=new Engine(new File(a[0],"study.json"));
    study.run("start",Engine.obj("write",true));
    try{
      JSONObject exercise=Engine.obj("topic","数学","text","完成了一次配方","kind","exercise","subject","self",
          "source_id","exercise-1","occurred_on","2025-01-01","method","补全平方后消元","stage","提示后完成");
      study.rpc(Engine.obj("method","tools/call","params",Engine.obj("name","remember","arguments",exercise)));
      JSONObject find=Engine.obj("method","tools/call","params",Engine.obj("name","recall",
          "arguments",Engine.obj("query","消元","search_field","method")));
      String result=study.rpc(find).toString();
      assert result.contains("补全平方")&&result.contains("提示后完成")&&result.contains("days_ago");
      study.run("save",Engine.obj("topic","数学","text","参加竞赛","kind","goal","share",true));
      for(int i=0;i<8;i++)
        study.run("save",Engine.obj("topic","数学","text","练习"+i,"kind","exercise","share",true));
      find.getJSONObject("params").put("arguments",Engine.obj("query","数学","task","plan"));
      assert study.rpc(find).toString().contains("参加竞赛");
      try(InputStream in=new FileInputStream("personal_memory/web/methods.json")){study.loadRules(in);}
      study.run("save",Engine.obj("topic","出游","text","准备本地地图","method","断网时切换到离线副本","share",true));
      find.getJSONObject("params").put("arguments",Engine.obj("query","现场演示","task","analogy","method","掉线时使用备用材料"));
      assert study.rpc(find).toString().contains("本地地图");
      try(InputStream in=new FileInputStream("personal_memory/web/transfer.json")){study.loadTransfer(in);}
      assert study.guide.contains("主通道");
      study.run("save",Engine.obj("topic","换机","text","留好通讯录","method","先备份，出错就恢复","share",true));
      study.run("save",Engine.obj("topic","游戏","text","干扰记录","method","保护设备，更新版本","share",true));
      JSONObject args1=Engine.obj("query","调色","task","analogy","method","保护可回退版本");
      find.getJSONObject("params").put("arguments",args1);
      String actual=study.rpc(find).toString();
      assert actual.contains("留好通讯录")&&!actual.contains("干扰记录");
      args1.put("query","合同到期，怎么倒排工期？");
      assert study.rpc(find).toString().contains("recall_hint");
      args1.remove("method");
      args1.put("query","误删的设置能恢复吗？");
      assert study.rpc(find).toString().contains("留好通讯录");
      for(String goal:new String[]{"学素描","学油画"})
          study.run("save",Engine.obj("topic","艺术","kind","goal","text",goal,"fact_key","profile.target","share",true));
      for(String stage:new String[]{"独立完成","看过答案"})
          study.run("save",Engine.obj("topic","艺术","kind","exercise","text","【"+stage+"】比例","fact_key","skill.art","share",true));
      find.getJSONObject("params").put("arguments",Engine.obj("query","比例","task","plan"));
      String profile=study.rpc(find).toString();
      assert profile.contains("学油画")&&!profile.contains("学素描")&&profile.contains("independent_days");
      find.getJSONObject("params").put("arguments",Engine.obj("query","学素描"));
      assert !study.rpc(find).toString().contains("学素描");
    }finally{study.destroy();}
    char[] pass="白云与森林 mobile test".toCharArray();
    byte[] backup=prefs.exportArchive(pass);
    assert !new String(backup,StandardCharsets.UTF_8).contains("平时要冰");
    Engine copy=new Engine(new File(a[0],"restored.json"));
    boolean failed=false;
    try{copy.previewArchive(backup,"wrong pass test".toCharArray());}catch(IOException ex){failed=true;}
    assert failed;
    Engine.Preview preview=copy.previewArchive(backup,pass);
    assert preview.count==5;
    copy.run("save",first);
    try{copy.restore(preview);assert false;}catch(IOException expected){}
    copy.restore(copy.previewArchive(backup,pass));
    assert copy.run("list",new JSONObject()).getJSONArray("memories").length()==5;
    assert !copy.rpc(lookup).toString().contains("红茶");
    JSONObject state=copy.run("cloudRead",new JSONObject());
    JSONObject live=state.getJSONArray("records").getJSONObject(0);
    assert live.getBoolean("restoring");
    String oldId=live.getString("id"), newId=Engine.rnd();
    JSONArray changes=new JSONArray().put(Engine.obj("id",oldId,"deleted",true))
        .put(live.put("id",newId).put("recoveredFrom",oldId));
    assert !copy.run("cloudCommit",Engine.obj("stamp","obsolete","changes",changes)).getBoolean("ok");
    assert copy.run("cloudCommit",Engine.obj("stamp",state.getString("stamp"),"changes",changes)).getBoolean("ok");
    JSONObject after=copy.run("cloudRead",new JSONObject());
    assert !after.toString().contains("restoring")&&after.toString().contains(newId);
    assert copy.run("list",new JSONObject()).getJSONArray("memories").length()==5;
    backup[50]^=1;
    try{copy.previewArchive(backup,pass);assert false;}catch(IOException expected){}
    copy.destroy();
    prefs.destroy();
    System.out.println("Engine OK");
 }
}
