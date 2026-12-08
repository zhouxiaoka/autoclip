const {test}=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module'),ts=require('typescript')
const file=path.resolve(__dirname,'../src/features/studio/draftExportState.ts'),m=new Module(file,module)
m._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText,file)
const state=m.exports.draftExportState
const draft={id:'d1',revision:2}
const job=(id,status,revision=2,time=1)=>({job_id:id,draft_id:'d1',revision,status,created_at:`2026-09-23T00:00:0${time}Z`})
test('unrendered and older revision exports never count as current video',()=>{
 assert.equal(state(draft,[]).status,'draft')
 const s=state(draft,[job('old','completed',1)])
 assert.equal(s.status,'updated');assert.equal(s.completed,undefined);assert.equal(s.previous.job_id,'old')
 assert.equal(state(draft,[{...job('other','completed'),draft_id:'d2'},job('future','completed',3)]).status,'draft')
})
test('queued and running current exports have distinct progress states',()=>{
 assert.equal(state(draft,[job('q','queued')]).status,'queued')
 assert.equal(state(draft,[job('r','running')]).status,'rendering')
 assert.equal(state(draft,[job('old','running',1)]).status,'draft')
})
test('failed re-export does not hide a valid completed file for the same revision',()=>{
 const s=state(draft,[job('failed','failed',2,2),job('ready','completed')])
 assert.equal(s.status,'ready');assert.equal(s.completed.job_id,'ready');assert.equal(s.failure.job_id,'failed')
 assert.equal(state(draft,[job('failed','failed')]).status,'failed')
})
test('active re-export retains current download, and unordered histories are sorted without mutation',()=>{
 const jobs=[job('older','completed',2,1),job('newest','completed',2,3),job('running','running',2,4)]
 const snapshot=JSON.stringify(jobs),s=state(draft,jobs)
 assert.equal(s.status,'rendering');assert.equal(s.active.job_id,'running');assert.equal(s.completed.job_id,'newest')
 assert.equal(JSON.stringify(jobs),snapshot)
})
test('a recovered portrait design keeps a same-revision classic export in history',()=>{
 const recovered={...draft,aspect:'portrait',html_template:'news'}
 const classic={...job('old-classic','completed'),requested_template:'classic'}
 const design={...job('new-design','completed'),requested_template:'news'}
 assert.equal(state(recovered,[classic]).status,'updated')
 assert.equal(state(recovered,[classic]).previous.job_id,'old-classic')
 assert.equal(state(recovered,[design,classic]).completed.job_id,'new-design')
 assert.equal(state({...recovered,aspect:'landscape'},[classic]).status,'ready')
 assert.equal(state(recovered,[classic],false).status,'ready')
 assert.equal(state(recovered,[{...job('older-design','completed'),html_template:'news'}]).status,'ready')
})

test('preview loads the newest completed export without requiring the current draft revision', () => {
 const latest=m.exports.latestCompletedDraftExport
 const rows=[
   job('old','completed',1,1),
   job('same-revision-old','completed',2,2),
   job('latest','completed',2,3),
   job('pending','running',3,4),
   job('failed','failed',3,5),
   {...job('other','completed',10),draft_id:'d2'},
 ]
 assert.equal(latest('d1',rows).job_id,'latest')
 assert.equal(latest('d1',[job('pending','queued')]), undefined)
})

test('preview keeps other variants out and includes a standalone re-export of this draft', () => {
 const latest=m.exports.latestCompletedDraftExport
 const variants=[
   {id:'selected',draft_id:'d1',render_job_id:'original'},
   {id:'other',draft_id:'d1',render_job_id:'other-current'},
 ]
 const rows=[
   job('original','completed',1),
   job('re-export','completed',2),
   job('other-current','completed',3),
   {...job('other-history','completed',4),variant_links:[['other']]},
 ]
 assert.equal(latest('d1',rows,variants,'selected').job_id,'re-export')
})

test('preview honors an explicitly opened completed export and defaults to the latest when it cannot play it', () => {
 const latest=m.exports.latestCompletedDraftExport
 const rows=[job('opened','completed',2,1),job('newest','completed',2,2),job('pending','running',3,3)]
 assert.equal(latest('d1',rows,[],undefined,'opened').job_id,'opened')
 assert.equal(latest('d1',rows,[],undefined,'pending').job_id,'newest')
 assert.equal(latest('d1',rows,[],undefined,'missing').job_id,'newest')
})
