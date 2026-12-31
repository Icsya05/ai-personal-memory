'use strict';
(()=>{
  const box=$('#disk'), warning=$('#vaultError'), sourceList=$('#sourceSelect');
  let proof, turn=0, busy=false;
  function clearPreview(){turn++;proof=null;$('#readyBackup').hidden=true}
  function clearPasswords(){for(const f of box.querySelectorAll('input[type=password]'))f.value=''}
  function message(text=''){warning.textContent=text;warning.hidden=!text}
  function action(selector,fn){
    const btn=$(selector);
    btn.onclick=async()=>{
      if(busy)return;
      message();busy=btn.disabled=true;
      try{await fn()}catch(e){message(e.message||'操作失败，请稍后重试。')}
      finally{busy=btn.disabled=false}
    };
  }
  function draw(s){
    const clock=p=>new Date(p.time*1000).toLocaleString('zh-CN',{hour12:false});
    $('#lastSaved').textContent=s.local.length?clock(s.local[0]):'暂无本机还原点';
    $('#saveInfo').textContent=s.windows?'保留最近 12 个版本 · 仅当前 Windows 账户可恢复':'可下载加密副本';
    $('#autoSetup').hidden=!s.windows||!!s.folder;
    $('#autoActive').hidden=!s.folder;
    $('#autoFolder').textContent=s.folder||'';
    $('#useCloud').hidden=!s.onedrive;
    $('#useCloud').onclick=()=>$('#folderInput').value=s.onedrive;
    sourceList.replaceChildren(new Option('从加密文件恢复',''));
    for(const point of s.local)sourceList.add(new Option('本机 · '+clock(point),point.id));
    $('#importFields').hidden=false;clearPreview();message(s.error||'');
  }
  function tab(send){
    $('#sendBackup').hidden=!send;$('#recoverBackup').hidden=send;
    $('#toExport').classList.toggle('active',send);$('#toRestore').classList.toggle('active',!send);
    clearPasswords();clearPreview();message();
  }
  $('#toExport').onclick=()=>tab(true);
  $('#toRestore').onclick=()=>tab(false);
  $('#local').onclick=async()=>{
    tab(true);box.showModal();
    try{draw(await api('/backup'))}catch(e){message(e.message)}
  };
  box.onclose=()=>{
    clearPasswords();clearPreview();$('#archiveInput').value='';$('#folderInput').value='';
    $('#autoSetup').open=false;
  };
  function password(){
    const pass=$('#exportPass').value;
    if([...pass.trim()].length<10)throw Error('请设置至少 10 个字符的备份密码。');
    if(pass!==$('#repeatPass').value)throw Error('两次输入的密码不一致。');
    return pass;
  }
  action('#exportFile',async()=>{
    const result=await api('/backup/export','POST',{password:password()});
    const bytes=Uint8Array.from(atob(result.file),c=>c.charCodeAt(0));
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'}));
    a.download='Shiyi-Windows-'+today()+'-'+Date.now()+'.shiyi';a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),60000);
    clearPasswords();toast('已生成加密副本，请确认下载位置');
  });
  action('#enableBackup',async()=>{
    const directory=$('#folderInput').value.trim().replace(/^"(.*)"$/,'$1');
    if(!directory)throw Error('请填写文件夹路径。');
    const pass=password();
    if(!confirm('将完整记忆库的加密副本自动写入以下目录？\n'+directory+'\n网盘目录可能自动上传加密文件。'))return;
    draw(await api('/backup/enable','POST',{password:pass,directory}));
    clearPasswords();toast('已开启自动备份');
  });
  action('#disableBackup',async()=>{
    if(confirm('停止写入此目录？已有文件会保留。'))draw(await api('/backup/disable','POST',{}));
  });
  action('#retryBackup',async()=>{
    const info=await api('/backup/retry','POST',{});draw(info);
    if(!info.error)toast('已写入新的备份版本');
  });
  sourceList.onchange=()=>{clearPasswords();clearPreview();$('#importFields').hidden=!!sourceList.value};
  $('#archiveInput').onchange=$('#importPass').oninput=clearPreview;
  async function input(){
    if(sourceList.value)return {local:sourceList.value};
    const f=$('#archiveInput').files[0];
    if(!f||f.size>32*1024*1024+52)throw Error('请选择有效的 Windows 备份，最大 32 MB。');
    const password=$('#importPass').value;
    const file=await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(reader.result.split(',')[1]);
      reader.onerror=()=>reject(Error('读取失败，请先将文件下载到本机。'));
      reader.readAsDataURL(f);
    });
    return {file,password};
  }
  action('#previewBackup',async()=>{
    clearPreview();const request=turn;
    const result=await api('/backup/preview','POST',await input());
    if(request!==turn)return;
    $('#backupSummary').textContent=result.count+' 条记忆 · '+result.documents+' 份来源资料 · '+result.projects+' 个长任务（将替换现有 '+result.before_projects+' 个，恢复后需重新授权）';
    $('#backupBefore').textContent='确认后将替换本机的 '+result.before+' 条记忆，含历史记录。再次开启同步时会与云端合并，已删记录用新编号恢复，同一记录有不同内容时备份版本留在历史。';
    if(result.references)$('#backupSummary').textContent+='；另合并 '+result.references+' 份参考资料（不覆盖现有修改）';
    proof=result.confirm;
    $('#readyBackup').hidden=false;$('#readyBackup').scrollIntoView({block:'nearest'});
  });
  action('#applyBackup',async()=>{
    const notice=$('#autoFolder').textContent?'恢复后也会向已启用的备份目录写入加密副本。':'';
    if(!proof||!confirm('确定用已验证的备份替换当前记忆库？'+notice))return;
    const confirmCode=proof;
    const result=await api('/backup/restore','POST',{...await input(),confirm:confirmCode});
    box.close();go('all');await refresh();toast('已恢复 '+result.restored+' 条记忆');
  });
})();
