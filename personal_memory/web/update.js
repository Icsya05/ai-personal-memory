/* Only native code discovers, verifies and installs packages. The page receives summaries. */
(()=>{
  'use strict';
  const button=document.getElementById('updateOpen');
  if(!button)return;
  const label=document.getElementById('updateLabel')||button;
  const mobile=!!window.Handset;
  const call=(action,data={})=>mobile?run('update'+action[0].toUpperCase()+action.slice(1),data):
    api('/update/'+action,action==='info'?'GET':'POST',action==='info'?undefined:data);
  const dialog=document.createElement('dialog');
  dialog.id='updateDialog';
  const heading=document.createElement('h2');heading.textContent='软件更新';
  const version=document.createElement('p'),status=document.createElement('p');
  status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const check=document.createElement('button');check.textContent='检查更新';check.type='button';
  const install=document.createElement('button');install.textContent='下载并安装';install.type='button';install.hidden=true;
  const close=document.createElement('button');close.textContent='关闭';close.type='button';
  const row=document.createElement('div');row.className='line';row.append(check,install,close);
  dialog.append(heading,version,status,row);document.body.append(dialog);
  let latest=null,busy=false,enabled=false;
  function paint(data){
    enabled=!!data.enabled;latest=data.available||null;
    version.textContent='当前版本：'+data.current;
    check.disabled=!enabled||busy;
    install.hidden=!latest;install.disabled=busy;
    label.textContent=latest?'软件更新（有新版）':'软件更新';
    status.textContent=!enabled?'这个安装包尚未启用安全更新，请等待下一次正式发布。':
      latest?'发现新版本 '+latest+'（约 '+(data.size/1048576).toFixed(1)+' MiB），安装包会自动校验。':'当前没有待安装的新版本。';
  }
  async function refresh(show){
    if(busy||!enabled)return;
    busy=true;check.disabled=install.disabled=true;
    if(show)status.textContent='正在检查新版…';
    try{paint(await call('check'))}catch(e){if(show)status.textContent='检查更新失败，请稍后重试。'}
    finally{busy=false;check.disabled=!enabled;install.disabled=false}
  }
  button.onclick=async()=>{
    if(!dialog.open)dialog.showModal();
    if(busy)return;
    try{paint(await call('info'))}catch(e){status.textContent='无法读取版本信息。'}
  };
  check.onclick=()=>refresh(true);
  close.onclick=()=>dialog.close();
  install.onclick=async()=>{
    if(busy||!latest)return;
    if(!confirm('下载并安装 '+latest+'？原有记忆和账户不会被清除。'))return;
    busy=true;check.disabled=install.disabled=true;status.textContent='正在下载并校验安装包，请保持应用打开…';
    try{
      const result=await call('install',{version:latest});
      status.textContent=result.permission_required?'请在系统页面允许拾忆安装应用，返回后再次点击“下载并安装”。':
        result.launched?'安装界面已打开，请按系统提示完成。':'未完成安装，请重试。';
    }catch(e){status.textContent='更新未完成，原有版本仍可使用。请稍后重试。'}
    finally{busy=false;check.disabled=!enabled;install.disabled=false}
  };
  setTimeout(async()=>{try{paint(await call('info'));if(enabled)await refresh(false)}catch(e){}},1800);
})();
