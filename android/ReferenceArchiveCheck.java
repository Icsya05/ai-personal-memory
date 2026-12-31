package app.shiyi.memory;
import org.json.*;
public class ReferenceArchiveCheck {
 public static void main(String[] args)throws Exception{
  class Disk implements ReferenceStore.Disk{
    byte[] data;
    public byte[] load(){return data;}
    public void save(byte[] b){data=b;}
  }
  Disk disk=new Disk(); ReferenceStore store=new ReferenceStore(disk);
  JSONObject first=store.run("referenceArchive",new JSONObject());
  assert first.isNull("base")&&first.getJSONArray("rows").length()==0;
  JSONObject add=Engine.obj("stamp",first.getString("stamp"),"topic","Synthetic","kind","knowledge","text","Summary",
    "body","完整参考资料 https://fixture.invalid/a\nNext paragraph","occurred_on","2025-01-01");
  JSONObject created=store.run("referenceSave",add);assert created.getBoolean("ok");
  JSONObject next=store.run("cloudReferences",new JSONObject());assert next.getJSONArray("rows").length()==1;
  JSONObject row=next.getJSONArray("rows").getJSONObject(0);
  assert row.getString("subject").equals("reference")&&row.getString("body").contains("fixture.invalid");
  assert !store.run("referenceSave",add).getBoolean("ok");
  boolean blocked=false;
  try{store.run("referenceSave",Engine.obj("stamp",next.getString("stamp"),"topic","Credential","kind","knowledge","text","Summary",
      "body","password: synthetic-secret","occurred_on","2025-01-01"));}catch(Exception e){blocked=true;}
  assert blocked;
  JSONObject base=Engine.obj(row.getString("id"),ReferenceStore.digest(row));
  assert store.run("cloudReferencecommit",Engine.obj("stamp",next.getString("stamp"),"rows",next.getJSONArray("rows"),"rev",1,"base",base)).getBoolean("ok");
  ReferenceStore restored=new ReferenceStore(disk);JSONObject reopened=restored.run("referenceArchive",new JSONObject());
  assert reopened.getLong("rev")==1&&reopened.getJSONArray("rows").getJSONObject(0).getString("body").equals(row.getString("body"));
  assert restored.run("referenceRemove",Engine.obj("stamp",reopened.getString("stamp"),"id",row.getString("id"))).getBoolean("ok");
  JSONObject deleted=restored.run("cloudReferences",new JSONObject());assert deleted.getJSONArray("rows").getJSONObject(0).getBoolean("deleted");
  boolean omitted=false;try{restored.run("cloudReferencecommit",Engine.obj("stamp",deleted.getString("stamp"),"rows",new JSONArray(),"rev",2,"base",new JSONObject()));}catch(Exception e){omitted=true;}
  assert omitted;
  char[] pass="synthetic reference password".toCharArray();
  byte[] archive=store.exportArchive(pass);
  Disk otherDisk=new Disk(); ReferenceStore other=new ReferenceStore(otherDisk);
  assert other.run("referenceSave",add).getBoolean("ok");
  // The current tombstone must not be resurrected even by a valid older archive.
  byte[] liveArchive=other.exportArchive(pass);
  other.restore(other.preview(archive,pass));
  assert other.run("referenceArchive",new JSONObject()).getJSONArray("rows").length()==2;
  byte[] combined=other.exportArchive(pass);
  restored.restore(restored.preview(liveArchive,pass));
  assert restored.run("referenceArchive",new JSONObject()).getJSONArray("rows").length()==2;
  restored.restore(restored.preview(combined,pass));
  assert restored.run("referenceArchive",new JSONObject()).getJSONArray("rows").length()==2;
  JSONObject pendingRows=restored.run("referenceArchive",new JSONObject());
  assert pendingRows.getJSONObject("base").similar(base);
  String removedId=row.getString("id");
  assert other.run("cloudReferences",new JSONObject()).getJSONObject("restored").getString(removedId).equals(removedId);
  JSONObject cloudRow=new JSONObject(row.toString()).put("body","Cloud current reference");
  JSONArray currentRows=new JSONArray().put(cloudRow);
  JSONObject currentBase=Engine.obj(removedId,ReferenceStore.digest(cloudRow));
  // A pending historical tombstone may be replaced by a current live row.
  Disk freshDisk=new Disk(); ReferenceStore fresh=new ReferenceStore(freshDisk);
  fresh.restore(fresh.preview(archive,pass));
  JSONObject provisional=fresh.run("cloudReferences",new JSONObject());
  assert provisional.getJSONArray("rows").getJSONObject(0).getBoolean("deleted");
  assert fresh.run("cloudReferencecommit",Engine.obj("stamp",provisional.getString("stamp"),"rows",currentRows,"rev",1,"base",currentBase)).getBoolean("ok");
  fresh.restore(fresh.preview(archive,pass));
  assert fresh.run("cloudReferences",new JSONObject()).getJSONArray("rows").getJSONObject(0).getString("body").equals("Cloud current reference");
  byte[] authoritativeBackup=fresh.exportArchive(pass);
  Disk copyDisk=new Disk(); ReferenceStore copied=new ReferenceStore(copyDisk);
  JSONObject copiedStart=copied.run("cloudReferences",new JSONObject());
  assert copied.run("cloudReferencecommit",Engine.obj("stamp",copiedStart.getString("stamp"),"rows",next.getJSONArray("rows"),"rev",1,"base",base)).getBoolean("ok");
  copied.restore(copied.preview(authoritativeBackup,pass));
  JSONObject copyState=copied.run("cloudReferences",new JSONObject());
  JSONObject copyOrigins=copyState.getJSONObject("restored");
  String copyId=copyOrigins.keys().next();
  assert !copyId.equals(removedId)&&copyOrigins.getString(copyId).equals(removedId);
  Disk thirdDisk=new Disk(); ReferenceStore third=new ReferenceStore(thirdDisk);
  third.restore(third.preview(copied.exportArchive(pass),pass));
  assert third.run("cloudReferences",new JSONObject()).getJSONObject("restored").getString(copyId).equals(removedId);
  JSONArray remoteDeleted=new JSONArray().put(Engine.obj("id",removedId,"deleted",true));
  JSONObject deletedBase=Engine.obj(removedId,ReferenceStore.digest(remoteDeleted.getJSONObject(0)));
  assert copied.run("cloudReferencecommit",Engine.obj("stamp",copyState.getString("stamp"),"rows",remoteDeleted,"rev",2,"base",deletedBase)).getBoolean("ok");
  assert copied.run("cloudReferences",new JSONObject()).getJSONArray("rows").length()==1;
  ReferenceStore.Preview pending=restored.preview(combined,pass);
  JSONObject now=restored.run("referenceArchive",new JSONObject());
  restored.run("referenceSave",new JSONObject(add.toString()).put("stamp",now.getString("stamp")));
  boolean stale=false;try{restored.restore(pending);}catch(Exception e){stale=true;}assert stale;
  System.out.println("PASS native reference store, account-independent archive, stale write, credential exclusion, explicit tombstones, restart, partial commit denied");
 }
}
