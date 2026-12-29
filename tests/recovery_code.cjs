const assert=require('node:assert/strict')
const {webcrypto}=require('node:crypto')
global.crypto=webcrypto
const {derive,makeRecoveryCode,readRecoveryCode}=require('../personal_memory/web/cloud.js')
;(async()=>{
 const binding='aaaaaaaaaaaaaaaaaaaa/fixture-owner'
 const key=await derive('synthetic recovery phrase',binding)
 const code=await makeRecoveryCode(key,binding)
 assert.match(code,/^SYR1-[A-Za-z0-9_-]{43}-[a-f0-9]{12}$/)
 assert.equal(await readRecoveryCode(code,binding),key)
 assert.equal(await readRecoveryCode('  '+code+'  ',binding),key)
 await assert.rejects(()=>readRecoveryCode(code,'aaaaaaaaaaaaaaaaaaaa/other-owner'))
 await assert.rejects(()=>readRecoveryCode(code.slice(0,-1)+(code.endsWith('0')?'1':'0'),binding))
 await assert.rejects(()=>readRecoveryCode('SYR1-invalid',binding))
 await assert.rejects(()=>makeRecoveryCode('not-a-32-byte-key',binding))
 console.log('PASS trusted-device recovery code restores the existing encrypted key; wrong owner and typo rejected')
})().catch(e=>{console.error(e);process.exitCode=1})
