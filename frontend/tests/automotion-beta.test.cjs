const {test} = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const {loadTs} = require('./load-ts.cjs')
const React = require('react')
const {renderToStaticMarkup} = require('react-dom/server')
const studio = path.resolve(__dirname,'../src/features/studio')

test('director is opt-in and can be disabled even when a template is selected', () => {
  const {default: Option} = loadTs(path.join(studio,'MotionOption.tsx'),{'../../i18n':{t:key=>key}})
  for(const value of [undefined, false, true]) {
    const output = renderToStaticMarkup(React.createElement(Option,{value,onChange:()=>{}}))
    assert.equal(output.includes('checked=""'),value===true)
    assert.match(output,/motion.beta.hint/)
  }
})

test('batch payload distinguishes an old project from explicit off and on',()=>{
  const {batchImportBody}=loadTs(path.join(studio,'batchImportQueue.ts'),{'./pasteStart':{},__globals:{FormData,crypto:require('node:crypto').webcrypto}})
  for(const flag of [undefined,false,true]){
    const options={goal:'auto',language:'source',instruction:'',motion_director:flag}
    const form=batchImportBody({file:new File(['x'],'clip.mp4')},{options,platforms:['tiktok']},'flow',{},'editorial')
    assert.equal(form.get('motion_director'),flag===undefined?null:String(flag))
    assert.equal(form.get('html_template'),'editorial')
  }
})
