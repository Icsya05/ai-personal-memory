// No dependencies. The Sites workflow must assign the real owner-private project id first.
import {mkdir,readFile,copyFile,cp,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {resolve,dirname} from 'node:path';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const manifest=JSON.parse(await readFile(resolve(root,'.openai','hosting.json'),'utf8'));
if(typeof manifest.project_id!=='string'||!manifest.project_id.startsWith('appgprj_')||
   manifest.d1!=='DB'||!manifest.capabilities?.includes('mcp')||manifest.static)throw Error('Register a private owner Site and persist its project id using Sites first.');
const out=resolve(root,'dist');
await mkdir(resolve(out,'.openai'),{recursive:true});
await mkdir(resolve(out,'server'),{recursive:true});
await writeFile(resolve(out,'.openai','hosting.json'),JSON.stringify(manifest,null,2)+'\n');
await copyFile(resolve(root,'worker','index.js'),resolve(out,'server','index.js'));
await cp(resolve(root,'drizzle'),resolve(out,'drizzle'),{recursive:true});
console.log('Prepared private Site worker, manifest, and D1 migration. No secrets in the artifact.');
