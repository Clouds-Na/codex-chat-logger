// No log is needed to configure a project. The host supplies its identity.
const settingsUI=(()=>{
 const dialog=$('settingsDialog'),close=$('closeSettings'),retry=$('retrySettings');
 const status=$('settingsStatus');
 const controls={defaultOn:$('defaultOn'),mode:$('recordMode'),autoRebuild:$('autoRebuild'),
  pageSize:$('prefSize'),startPage:$('prefStart'),order:$('prefOrder')};
 const tabs=[...$('prefTabs').querySelectorAll('button')],reset=$('resetPrefs');
 let saved=null,busy=false,pane='recordOptions',confirming=false;
 async function readPrefs(){
  const r=await request('tools/call',{name:'read_shiye_settings',arguments:{}});
  return r.structuredContent??JSON.parse(r.content[0].text);
 }
 function layout(){
  $('prefTabs').hidden=confirming;
  $('resetOptions').hidden=!confirming;
  for(const tab of tabs){
   const active=tab.dataset.pane===pane;
   tab.setAttribute('aria-pressed',String(active));
   $(tab.dataset.pane).hidden=confirming||!active||(!saved&&pane!=='aboutShiye');
  }
  status.parentElement.hidden=confirming||pane==='aboutShiye';
  reset.hidden=!saved||!retry.hidden;
 }
 for(const tab of tabs)tab.onclick=()=>{pane=tab.dataset.pane;layout()};
 reset.onclick=()=>{confirming=true;layout();$('cancelPrefs').focus()};
 $('cancelPrefs').onclick=()=>{confirming=false;layout();reset.focus()};
 $('confirmPrefs').onclick=()=>{confirming=false;layout();sync('reset')};
 $('prefVersion').textContent='v__VERSION__';
 for(const link of $('aboutShiye').querySelectorAll('a'))link.onclick=async e=>{
  e.preventDefault();
  try{await request('ui/open-link',{url:link.href})}
  catch{$('aboutError').textContent='请在浏览器中打开 '+link.href}
 };
 function render(data){
  $('prefProject').textContent=data.project;
  controls.defaultOn.checked=data.defaultOn;
  controls.mode.value=data.mode;
  controls.autoRebuild.checked=data.autoRebuild;
  for(const key of ['pageSize','startPage','order'])controls[key].value=data[key];
  const first=data.startPage==='first',asc=data.order==='asc';
  $('prefExample').textContent=(first?'第一页':'最后一页')+' · '+(first===asc?'最早':'最新')+'的对话所在页';
  $('prefTip').textContent=searchUI.active()?'退出搜索后应用阅读偏好。':'关闭设置后应用更改。';
  const effective=$('recordEffective');
  effective.dataset.on=String(data.enabled);
  effective.textContent=data.enabled?'此项目已开启自动记录':'此项目已暂停自动记录';
  $('rebuildHint').textContent=data.enabled?'删除日志后，下次对话结束时恢复历史。':'自动记录已关闭，重建偏好保留。';
 }
 async function sync(key){
  if(busy)return;
  busy=true;
  const write=Boolean(key);
  const el=controls[key];
  const value=key==='reset'?true:key==='pageSize'?Number(el.value):el?.type==='checkbox'?el.checked:el?.value;
  const args=write?{revision:saved.revision,key,value}:{};
  dialog.setAttribute('aria-busy','true');
  retry.hidden=true;
  close.disabled=write;
  reset.disabled=true;
  for(const tab of tabs)tab.disabled=write;
  $('openSettings').disabled=true;
  for(const control of Object.values(controls))control.disabled=true;
  status.textContent=write?'正在保存…':'正在读取设置…';
  let ok=false;
  try{
   const result=write?await request('tools/call',{name:'update_shiye_settings',arguments:args}):null;
   const data=write?(result.structuredContent??JSON.parse(result.content[0].text)):await readPrefs();
   if(data.error||!data.revision){
    status.textContent=data.error||'未能读取设置，请更新插件并重试。';
    return;
   }
   if(['pageSize','startPage','order','reset'].includes(key))pendingReading=data;
   saved=data;
   render(data);
   status.textContent=key==='reset'?'✓ 已恢复默认设置':write?'✓ 已保存':'更改后自动保存';
   ok=true;
  }catch{
   status.textContent=write?'未能确认保存结果，请重新读取。':'读取失败，请检查插件连接。';
  }finally{
   busy=false;
   $('openSettings').disabled=false;
   close.disabled=false;
   reset.disabled=false;
   for(const tab of tabs)tab.disabled=false;
   dialog.removeAttribute('aria-busy');
   if(ok){
    for(const control of Object.values(controls))control.disabled=false;
    controls.autoRebuild.disabled=!saved.enabled;
   }else{
    if(saved)render(saved);
    retry.hidden=false;
   }
   layout();
   if(ok&&write)(el||reset).focus({preventScroll:true});
  }
 }
 $('openSettings').onclick=()=>{
  if(dialog.open||busy)return;
  saved=null;
  pane='recordOptions';confirming=false;
  $('aboutError').textContent='';
  layout();
  dialog.showModal();
  sync();
 };
 for(const [key,el] of Object.entries(controls))el.onchange=()=>sync(key);
 retry.onclick=()=>sync();
 close.onclick=()=>dialog.close();
 dialog.onclose=()=>{if(pendingReading&&!searchUI.active())show(0)};
 dialog.oncancel=e=>{
  if(close.disabled||confirming)e.preventDefault();
  if(confirming)$('cancelPrefs').click();
 };
 dialog.onclick=e=>{
  if(e.target!==dialog||close.disabled)return;
  const r=dialog.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
 };
 return {readPrefs};
})();
