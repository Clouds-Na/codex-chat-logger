const exportUI=(()=>{
 const dialog=$('exportDialog'),button=$('openExport'),close=$('closeExport');
 const choices=$('exportChoices'),actions=$('exportActions'),finish=$('finishExport');
 const skip=$('skipExport');
 let current,kind,busy=false,token=null;
 function bind(data){current=data;button.disabled=!data||data.error==='thread'}
 function display(mode,title,text){
  busy=mode==='busy';
  dialog.setAttribute('aria-busy',String(busy));
  $('exportTitle').textContent=title;
  $('exportInfo').textContent=text;
  choices.hidden=mode!=='menu';
  actions.hidden=busy||mode==='menu';
  close.disabled=busy;
  skip.hidden=mode!=='missing';
  finish.textContent=mode==='done'?'完成':'取消';
  if(dialog.open&&!busy)(mode==='done'?finish:close).focus();
 }
 button.onclick=()=>{
  if(!current||dialog.open)return;
  display('menu','导出会话',(current.title?current.title+'\n':'')+'从本机历史导出当前会话的全部已结束对话。');
  dialog.showModal();
 };
 close.onclick=finish.onclick=()=>dialog.close();
 dialog.oncancel=e=>{if(busy)e.preventDefault()};
 dialog.onclose=()=>{
  if(token)call('cancel').catch(()=>{});
 };
 dialog.onclick=e=>{
  if(busy||e.target!==dialog)return;
  const r=dialog.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
 };
 for(const item of choices.querySelectorAll('button')){
  item.onclick=()=>{kind=item.dataset.kind;run('check')};
 }
 skip.onclick=()=>run('continue');
 function call(action){
  const args={kind,action,...(token?{token}:{})};
  token=null;
  return request('tools/call',{name:'export_shiye_log',arguments:args},300000);
 }
 async function run(action){
  if(busy)return;
  display('busy','正在导出',kind==='copy'?'正在准备图文文件…':'准备完成后，请在系统窗口中选择保存位置。');
  try{
   const result=await call(action);
   const d=result.structuredContent??JSON.parse(result.content[0].text);
   if(d.error)return display('done','未能导出',d.error);
   if(d.status==='missing'){
    token=d.token;
    display('missing','部分截图无法恢复',
     '共 '+d.images+' 张截图，其中 '+d.missing+' 张无法恢复。\n继续导出会保留可用截图，并标注缺失位置。请在 5 分钟内确认。');
   }else if(d.status==='cancelled'){
    display('done','已取消导出','没有保存导出文件。');
   }else{
    const copied=d.status==='copied';
    display('done',copied?'图文文件已复制':'导出完成',d.filename+'\n'+d.count+' 轮对话'+
     (kind==='md'?' · '+d.images+' 处截图占位':' · '+(d.images-d.missing)+' 张截图'+(d.missing?' · 缺失 '+d.missing+' 张':''))+
     (copied?'\n\n请在目标文件夹按 Ctrl + V 粘贴。建议在 24 小时内完成。':''));
   }
  }catch{
   display('done','未能确认导出结果','请检查系统保存窗口、文件夹或剪贴板后再重试。');
  }
 }
 return {bind};
})();
