"use strict";

function memoryRulesForMode(canonical,mode,confirmWrite){
  const paragraphs=canonical.trim().split(/\r?\n/).filter(Boolean);
  if(paragraphs.length<5)throw new Error('Invalid memory rules');
  if(mode==='pause')return '暂停使用拾忆。除非用户明确恢复使用，否则不调用任何拾忆读取、写入、修改或删除工具。不要声称已查询或保存记忆。';
  if(mode==='manual'){
    paragraphs[0]='仅在用户明确要求使用拾忆时，调用已授权的拾忆工具；不要把其他用户的记忆、示例数据或其他记忆库混入本人的记录。';
    paragraphs[1]='用户明确请求读取或更新记忆时，才按照当前任务需要查询；不要无请求自动查询个人概览或详情。查不到就说明，不把旧信息当成现状。';
    paragraphs[3]='只有用户明确要求记录、修改或删除时，才先查重并按已授权范围执行；记录准确来源、日期、适用范围及证据，保留必要历史。写入后确认实际同步并回读，尚未同步明确说明。没有写权限就说明，不绕过授权。';
  }else if(mode!=='auto')throw new Error('Unknown mode');
  if(confirmWrite)paragraphs.push('任何写入、修改或删除记忆前，必须先取得用户本次明确确认；未获确认时只读或给出建议。');
  return paragraphs.join('\n');
}

function mountMemoryRules(container, copy, notify) {
  container.innerHTML = `
    <h3>AI 使用规则</h3>
    <p>连接后，将生成的规则追加到客户端个性化指令或个人 Skill，保留已有内容。DSH Go 可在「设置 → AI → 个性化 → 个人偏好」粘贴。保存后新开对话。</p>
    <label>调用方式 <select aria-label="调用方式" id="memoryRuleMode">
      <option value="auto">按需自动（推荐）</option><option value="manual">手动</option><option value="pause">暂停</option>
    </select></label>
    <p id="memoryRuleModeHelp">新对话先查个人概览，相关问题再查详情；普通问题不反复查。</p>
    <label><input type="checkbox" id="memoryRuleConfirm"> 每次写入、修改、删除前确认</label>
    <p>规则只是客户端使用方式，不会改变连接权限。只读连接不能写入；彻底停止访问请撤销授权或停止本机服务。</p>
    <button id="memoryRuleCopy" type="button">复制规则</button>
    <button id="memoryRulePreview" type="button">查看规则</button>
    <textarea readonly hidden rows="8" aria-label="通用规则"></textarea>`;
  const select=container.querySelector('#memoryRuleMode'),confirm=container.querySelector('#memoryRuleConfirm'),preview=container.querySelector('textarea'),copyButton=container.querySelector('#memoryRuleCopy'),previewButton=container.querySelector('#memoryRulePreview');
  const help=container.querySelector('#memoryRuleModeHelp');
  let canonical=null;
  async function getRules(){
    if(!canonical){
      const response=await fetch('/shiyi-memory-rules.txt');
      if(!response.ok)throw Error('Rule file unavailable');
      canonical=await response.text();
      if(!canonical.trim())throw Error('Empty rules');
    }
    return memoryRulesForMode(canonical,select.value,confirm.checked);
  }
  async function run(button,action){
    button.disabled=true;
    try{const rules=await getRules();preview.value=rules;await action(rules)}
    catch{notify('无法读取规则，请检查本机安装后重试。')}
    finally{button.disabled=false;}
  }
  function refresh(){
    const paused=select.value==='pause';
    confirm.disabled=paused;
    help.textContent=paused?'暂停模式不读写任何拾忆记录。':select.value==='manual'?'仅在你明确要求时读取或写入。':'新对话先查个人概览，相关问题再查详情；普通问题不反复查。';
    if(!preview.hidden){preview.value='';void run(previewButton,()=>{});}
  }
  select.onchange=refresh;confirm.onchange=refresh;
  copyButton.onclick=()=>run(copyButton,copy);
  previewButton.onclick=()=>{if(!preview.hidden){preview.hidden=true;previewButton.textContent='查看规则';return}void run(previewButton,()=>{preview.hidden=false;previewButton.textContent='收起规则'});};
}
