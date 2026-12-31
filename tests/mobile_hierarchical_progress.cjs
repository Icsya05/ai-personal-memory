const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const element=(tag,text='')=>({tag,text,children:[],setAttribute(){},append(...xs){this.children.push(...xs)}});
const ctx=vm.createContext({document:{addEventListener(){},createElement:element},el:()=>({addEventListener(){}}),
 today:()=> '2026-12-31',node:element,taskBox:(cls,...xs)=>{const e=element(cls);e.append(...xs);return e}});
vm.runInContext(fs.readFileSync('android/assets/tasks.js','utf8'),ctx);
const root={id:'a'.repeat(32),kind:'milestone',occurred_on:'2026-12-30',milestone_state:'active',body:'Criteria'};
const child={...root,id:'b'.repeat(32),body:'【所属阶段：'+root.id+'】\nCriteria\n\n【完成依据】\nVerified',milestone_state:'done'};
assert.equal(ctx.mobileStageParts(child.body).parent,root.id);
assert.equal(ctx.taskCompletionEvidence('【所属阶段：'+root.id+'】\n\n\n【完成依据】\nVerified'),false);
const progress=ctx.mobileTaskProgress([root,child]);
assert.equal(progress.children[0].children[0].text,'0/1 已确认完成');
const done={...root,milestone_state:'done',body:'Criteria\n\n【完成依据】\nVerified'};
assert.equal(ctx.mobileTaskProgress([done,child]).children[0].children[0].text,'1/1 已确认完成');
assert.equal(ctx.mobileTaskProgress([done,{...child,milestone_state:'active'}]).children[0].children[0].text,'0/1 已确认完成');
console.log('PASS mobile hierarchy, evidence and no double-counting');
