// Development only: node tests/panel_browser.cjs (Playwright + Edge).
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const html=execFileSync('python',['-B','-X','utf8','-c',
 'import sys;sys.path.insert(0,"plugins/chat-logger/panel");import server;print(server.html())'],{encoding:'utf8'});
const question='**阅读测试** 和 ~~删除~~，行内代码 ' + '\x60a < b\x60';
const code='def show(x):\n    print("<tag>", x)  # 中文\n';
const answer=[
 '# 标题\n\n> 注释\n\n- [x] 已完成\n- [ ] 计划\n\n1. 第一项\n2. 第二项',
 '|左|中|右|\n|:--|:--:|--:|\n|'+ '宽'.repeat(65)+'|2|3|',
 '数学 $a^2$ 和 \\(x+1\\)\n\n$$\n\\frac{1}{2}\n$$\n\n\\[\\sum_{i=1}^n i\\]',
 '~~~python\n'+code+'~~~','~~~cpp\nint main() { return 0; }\n~~~',
 '~~~js\nconst x = true;\n~~~','~~~unknown\n$x$ <b>文本</b>\n~~~',
 '[链接](https://example.org/) ![不加载](https://example.invalid/image.png)',
 '<button onclick="alert(1)">普通文字</button> [无效](javascript:void(0))',
 '$\\badCommand$'
].join('\n\n');
(async()=>{
 const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'msedge'});
 try{
  const page=await browser.newPage({viewport:{width:320,height:720},reducedMotion:'reduce'});
  page.setDefaultTimeout(4500);
  const errors=[],network=[],calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>{
   if(r.request().url()==='https://example.invalid/')return r.fulfill({contentType:'text/html',body:'<style>*{margin:0;border:none}</style><iframe sandbox="allow-scripts" width="100%" height="710"></iframe>'});
   network.push(r.request().url());return r.abort();
  });
  await page.goto('https://example.invalid/');
  const png=await page.evaluate(()=>{
   const c=document.createElement('canvas');c.width=1200;c.height=900;
   c.getContext('2d').fillRect(0,0,1200,900);
   return c.toDataURL().split(',')[1];
  });
  let missing=true,empty=false,loaded=false;
  const defaults={defaultOn:true,mode:'inherit',autoRebuild:false,pageSize:10,startPage:'first',order:'asc'};
  const prefs={project:'会话日志统计',...defaults,revision:'d'.repeat(64)};
  let failSave=false;
  const shots=()=>calls.filter(m=>m.params?.name==='read_shiye_image').length;
  await page.exposeFunction('host',async m=>{
   calls.push(m);
   if(m.method!=='tools/call')return {};
   if(m.params.name.endsWith('_shiye_settings')){
    const {key,value}=m.params.arguments;
    if(key&&failSave)return {structuredContent:{error:'保存失败'}};
    if(key==='reset')Object.assign(prefs,defaults);
    else if(key)prefs[key]=value;
    return {structuredContent:{...prefs,enabled:prefs.mode==='inherit'?prefs.defaultOn:prefs.mode==='on'}};
   }
   if(m.params.name==='export_shiye_log'){
    const {kind,action}=m.params.arguments;
    if(kind==='zip'&&action==='check')return {structuredContent:{status:'missing',missing:1,images:2,token:'c'.repeat(32)}};
    if(action==='cancel')return {structuredContent:{status:'cancelled'}};
    return {structuredContent:{status:kind==='copy'?'copied':'saved',count:25,images:1,missing:0,filename:'测试.'+kind}};
   }
   if(m.params.name==='rebuild_shiye_log'){
    const create=empty;
    empty=false;
    return {structuredContent:{filename:'测试.md',count:21,images:2,elapsed:80,backup:create?null:'.backups/test.md.bak'}};
   }
   if(m.params.name==='read_shiye'&&m.params.arguments.manual)loaded=true;
   if(empty&&!loaded)return {structuredContent:{error:'empty',hasLog:false,title:'无日志测试',revision:'b'.repeat(64)}};
   const {number,pageSize,query,role,imagesOnly,lastPage,targetTurn,order}=m.params.arguments;
   let page=m.params.arguments.page||0;
   if(lastPage)page=Math.floor(20/pageSize);
   if(targetTurn)page=Math.floor((order==='desc'?21-targetTurn:targetTurn-1)/pageSize);
   if(query!==undefined){
    if(query==='slow')await new Promise(resolve=>setTimeout(resolve,800));
    const hits=query==='none'?0:1;
    return {structuredContent:{title:'测试',total:21,images:0,updated:'今日',page:0,pageSize,
     hits,occurrences:hits,rows:hits?[{n:1,matches:1,question:role==='ai'?'':query,
       answer:role==='user'?'':query,images:imagesOnly?1:0}]:[]}};
   }
   if(m.params.name==='read_shiye_image'){
    if(m.params.arguments.index===2&&missing)return {structuredContent:{error:'missing'}};
    return {structuredContent:{mime:'image/png',parts:1,digest:'test',chunk:png}};
   }
   if(number===11)return {structuredContent:{turn:{n:number,question,answer,images:2,
    sections:[question,'用户（补充）：第二张','']}}};
   const data=number?{turn:{question,answer}}:{title:'测试',hasLog:!empty,revision:(empty?'b':'a').repeat(64),total:21,images:0,updated:'今日',page,pageSize,
    rows:[{question,answer:answer.slice(0,180),n:order==='desc'?21-page*pageSize:page*pageSize+1,images:page?2:0}]};
   return {structuredContent:data};
  });
  await page.evaluate(html=>{
   window.onmessage=async e=>{const m=e.data;if(m.id)e.source.postMessage({jsonrpc:'2.0',id:m.id,result:await window.host(m)},'*')};
   document.querySelector('iframe').srcdoc=html;
  },html);
  const frame=page.frameLocator('iframe'),loc=s=>frame.locator(s);
  await loc('.preview').waitFor();
  await loc('#openSettings').click();
  await loc('#defaultOn:enabled').waitFor();
  assert(await loc('#defaultOn').isChecked());
  assert(await loc('#settingsDialog').evaluate(e=>e.scrollWidth<=e.clientWidth));
  await loc('#defaultOn').click();
  await loc('#recordEffective[data-on=false]').waitFor();
  assert(await loc('#autoRebuild').isDisabled());
  await loc('#recordMode').selectOption('on');
  await loc('#autoRebuild:enabled').click();
  await loc('#autoRebuild:enabled').waitFor();
  await page.keyboard.press('Escape');
  await loc('#openSettings').click();
  await loc('#autoRebuild:enabled').waitFor();
  assert(await loc('#autoRebuild').isChecked());
  failSave=true;
  await loc('#defaultOn').click();
  await loc('#retrySettings').waitFor();
  assert(!(await loc('#defaultOn').isChecked()));
  failSave=false;
  await loc('#retrySettings').click();
  await loc('#recordMode:enabled').waitFor();
  await loc('#closeSettings').click();
  assert.equal(await loc('.md').count(),0);
  assert(!(await loc('.preview').innerText()).includes('**'));
  await loc('summary').click();
  await loc('.md strong').waitFor();
  const count=async (s,n)=>assert.equal(await loc(s).count(),n,s);
  await count('.md math',4);
  await count('.md input:disabled',2);
  await count('.md input:checked',1);
  await count('th.align-center',1);
  await count('.md img,.md [onclick],.md script',0);
  await count('.md a',1);
  await count('.md .snippet',4);
  await count('.md pre code:has(span)',3);
  await count('.md code.language-unknown span',0);
  for(const width of [320,510,760]){
   await page.setViewportSize({width,height:720});
   assert(await loc('body').evaluate(e=>e.scrollWidth<=innerWidth));
   assert(await loc('table').evaluate(e=>e.scrollWidth>e.clientWidth));
  }
  await loc('.md a').click();
  assert(calls.some(m=>m.method==='ui/open-link'&&m.params.url==='https://example.org/'));
  // Stub clipboard to avoid modifying the user's clipboard.
  await loc('body').evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>window.copied=s}}));
  await loc('.codebar button').first().click();
  assert.equal(await loc('body').evaluate(()=>window.copied),code);
  await loc('#mode').click();
  await count('html.day',0);
  await loc('summary').click();
  await loc('.preview').waitFor();
  await loc('summary').click();
  await loc('.md strong').waitFor();
  assert.equal(calls.filter(m=>m.params?.arguments?.number).length,1);
  await loc('#next').click();
  await loc('.preview').waitFor();
  await count('.md',0);
  await loc('summary').click();
  await loc('.md strong').waitFor();
  await loc('.shot.ready').first().waitFor();
  assert.equal(await loc('.shot-count').innerText(),'2 张图片');
  await loc('.shot').last().scrollIntoViewIfNeeded();
  await loc('.shot.failed').waitFor();
  missing=false;
  await loc('.shot.failed').click();
  await loc('.shot.ready').nth(1).waitFor();
  assert.equal(shots(),3);
  await loc('.shot.ready').first().click();
  await loc('#full').waitFor();
  await loc('#plus').click();
  assert.equal(await loc('#scale').innerText(),'125%');
  await loc('#full').dblclick();
  assert.equal(await loc('#scale').innerText(),'100%');
  await page.keyboard.press('ArrowRight');
  await loc('#full').waitFor();
  assert.match(await loc('#position').innerText(),/2 \/ 2/);
  await loc('#backward').click();
  await loc('#full').waitFor();
  await page.keyboard.press('Escape');
  await loc('#viewer').waitFor({state:'hidden'});
  await loc('summary').click();
  await loc('summary').click();
  await loc('.shot.ready').first().waitFor();
  assert.equal(shots(),3);
  await loc('#refresh').click();
  await loc('.preview').waitFor();
  await count('.md',0);
  await loc('summary').click();
  await loc('.shot.ready').first().waitFor();
  assert(shots()>3);
  // Search uses the same card and remembers the ordinary reading page.
  await loc('#find').click();
  const done=()=>loc('#refresh:enabled').waitFor();
  await done();
  const input=loc('#query');
  const searches=()=>calls.filter(m=>m.params?.arguments?.query!==undefined);
  const start=searches().length;
  await input.dispatchEvent('compositionstart');
  await input.fill('pin');
  await page.waitForTimeout(310);
  assert.equal(searches().length,start);
  await input.dispatchEvent('compositionend');
  await input.fill('slow');
  await page.waitForTimeout(350);
  assert.equal(searches().at(-1).params.arguments.query,'slow');
  await input.fill('阅读');
  await done();
  await page.waitForTimeout(600);
  assert.equal(await loc('mark').first().innerText(),'阅读');
  await loc('#photos').click();await done();
  await loc('[data-role="user"]').click();await done();
  assert.equal(searches().at(-1).params.arguments.imagesOnly,true);
  await count('.preview mark',1);
  await loc('summary').click();
  await loc('.md strong mark').waitFor();
  await loc('.match-actions button').click();
  await loc('.located details[open]').waitFor();
  await loc('#returnHits').click();await done();
  assert.equal(await input.inputValue(),'阅读');
  await loc('.md strong mark').waitFor();
  await input.fill('none');await done();
  await loc('.notice').waitFor();
  assert(await loc('#next').isDisabled());
  await loc('#clearQuery').click();await done();
  assert.equal(await input.inputValue(),'');
  await loc('#leave').click();await done();
  assert.equal(await loc('#page').innerText(),'2');
  await loc('details[open]').waitFor();
  const exports=()=>calls.filter(m=>m.params?.name==='export_shiye_log').map(m=>m.params.arguments);
  await loc('#openExport').click();
  assert.match(await loc('#exportInfo').innerText(),/全部已结束对话/);
  assert(await loc('#exportDialog').evaluate(e=>e.scrollWidth<=e.clientWidth));
  await page.keyboard.press('Escape');
  await loc('#exportDialog').waitFor({state:'hidden'});
  assert.equal(exports().length,0);
  for(const kind of ['zip','copy','md']){
   await loc('#openExport').click();
   await loc('[data-kind="'+kind+'"]').click();
   if(kind==='zip'){
    await loc('#skipExport:text("继续导出")').waitFor();
    assert.match(await loc('#exportInfo').innerText(),/1 张无法恢复/);
    await loc('#skipExport').click();
   }
   await loc('#finishExport:text("完成")').waitFor();
   assert.equal(await loc('#exportTitle').innerText(),kind==='copy'?'图文文件已复制':'导出完成');
   await loc('#finishExport').click();
  }
  assert.deepEqual(exports().map(a=>a.action),['check','continue','check','check']);
  assert(exports().every(a=>!a.revision));
  assert.equal(exports()[1].token,'c'.repeat(32));
  assert.equal(await loc('#page').innerText(),'2');
  const writes=()=>calls.filter(m=>m.params?.name==='rebuild_shiye_log');
  await loc('#rebuild').click();
  await loc('#cancelBuild').click();
  assert.equal(writes().length,0);
  await loc('#rebuild').click();
  await loc('#confirmBuild').click();
  await loc('#cancelBuild:enabled').waitFor();
  assert.match(await loc('#rebuildDetail').innerText(),/test.md.bak/);
  await loc('#cancelBuild').click();await done();
  assert.deepEqual(writes()[0].params.arguments,{revision:'a'.repeat(64)});
  empty=true;
  await loc('#refresh').click();
  await loc('.create-log').waitFor();
  await loc('#openExport').click();
  await loc('[data-kind=zip]').click();
  await loc('#skipExport').waitFor();
  await loc('#closeExport').click();
  await loc('#openExport').click();
  await loc('[data-kind=md]').click();
  await loc('#finishExport:text("完成")').waitFor();
  assert.match(await loc('#exportInfo').innerText(),/25 轮/);
  assert.deepEqual(exports().slice(-3).map(a=>a.action),['check','cancel','check']);
  await loc('#finishExport').click();
  await loc('#openSettings').click();
  await loc('#recordMode:enabled').waitFor();
  await loc('#closeSettings').click();
  assert.equal(writes().length,1);
  assert(await loc('#find').isDisabled());
  await loc('#loadHistory').click();
  await loc('article').first().waitFor();
  assert(loaded);
  assert.equal(writes().length,1);
  assert(await loc('#find').isEnabled());
  await loc('#rebuild').click();
  assert.equal(await loc('#confirmBuild').innerText(),'确认生成');
  await loc('#confirmBuild').click();
  await loc('#cancelBuild:enabled').waitFor();
  await loc('#cancelBuild').click();
  await loc('article').waitFor();
  assert.deepEqual(writes()[1].params.arguments,{revision:'b'.repeat(64)});
  await loc('#openSettings').click();
  await loc('#defaultOn:enabled').waitFor();
  await loc('[data-pane=aboutShiye]').click();
  assert.match(await loc('#prefVersion').innerText(),/^v\d+\./);
  await loc('#aboutShiye a').first().click();
  assert(calls.some(m=>m.method==='ui/open-link'&&m.params.url.endsWith('codex-chat-logger')));
  await loc('[data-pane=readOptions]').click();
  for(const [id,value] of [['prefSize','5'],['prefStart','last'],['prefOrder','desc']]){
   await loc('#'+id).selectOption(value);
   await loc('#'+id+':enabled').waitFor();
  }
  await loc('#closeSettings').click();
  await loc('#page:text("5")').waitFor();
  assert.equal(await loc('#size').inputValue(),'5');
  await loc('#find').click();await done();
  await loc('.match-actions button').click();
  await loc('.located[data-turn="1"]').waitFor();
  assert.equal(await loc('#page').innerText(),'5');
  await loc('#returnHits').click();await done();
  await loc('#leave').click();await done();
  await loc('#openSettings').click();
  await loc('#resetPrefs:enabled').click();
  await loc('#cancelPrefs').click();
  assert.equal(prefs.order,'desc');
  await loc('#resetPrefs').click();
  await loc('#confirmPrefs').click();
  await loc('#defaultOn:enabled').waitFor();
  assert.equal(prefs.order,'asc');
  await loc('#closeSettings').click();
  await loc('#page:text("1")').waitFor();
  assert.equal(await loc('#size').inputValue(),'10');
  assert.deepEqual(network,[]);
  assert.deepEqual(errors,[]);
  console.log('Panel browser checks passed');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
