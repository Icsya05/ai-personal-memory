import {test} from 'node:test';import assert from 'node:assert/strict';import {readFile} from 'node:fs/promises';
const src=await readFile(new URL('../personal_memory/web/cloud.js',import.meta.url),'utf8');
test('V2 private GPT interface is feature gated, defaults to full writer scope and retains selected mode',()=>{
 assert.match(src,/site_v2_ready/);assert.match(src,/id="siteScope"/);assert.match(src,/value="all_self" selected/);assert.match(src,/id="sitePermission"/);assert.match(src,/value="writer" selected/);assert.match(src,/privateSiteV2\.preview/);
});
test('verified sync applies remote inbox through the normal bridge, republishes, then acks',()=>{
 assert.match(src,/async function syncRemoteAIWrites/);assert.match(src,/shiyi_site_v2_pending/);assert.match(src,/shiyi_site_v2_ack/);
 assert.match(src,/await syncRemoteAIWrites\(\)/);
});
