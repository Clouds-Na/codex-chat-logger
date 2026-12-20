// The dialog confirms the exact revision the user saw, including an absent log.
const rebuildUI=(()=>{
 const dialog=$('rebuildDialog'),action=$('confirmBuild'),cancel=$('cancelBuild');
 const button=$('rebuild'),title=$('rebuildTitle'),detail=$('rebuildDetail');
 let current=null,confirmed=null,busy=false;
 function reset(){current=null;button.disabled=true}
 function bind(data){
  if(data.revision&&(!data.error||data.error==='empty')){
   current=data;
   button.disabled=false;
  }
 }
 function empty(){
  if(!current)return;
  const create=document.createElement('button');
  create.className='create-log';
  create.textContent='立即生成日志';
  create.onclick=open;
  $('records').append(create);
 }
 function open(){
  if(!current||busy||dialog.open)return;
  confirmed=current;
  const missing=current.error==='empty';
  title.textContent=missing?'生成当前会话日志？':'重建当前会话日志？';
  detail.textContent=(missing?'从本地记录生成 Markdown 和截图，保存到当前项目的「会话日志」目录。':
   '将重新生成「'+current.title+'」的 Markdown 和截图。原文件会先备份到「会话日志/.backups/」，手写批注仅保留在备份中。')+
   '\n\n只处理当前会话中已结束的轮次，不会发送消息或删除 Codex 对话。';
  action.textContent=missing?'确认生成':'确认重建';
  action.hidden=false;
  cancel.textContent='取消';
  dialog.showModal();
 }
 dialog.oncancel=e=>{if(busy)e.preventDefault()};
 cancel.onclick=()=>dialog.close();
 button.onclick=open;
 action.onclick=async()=>{
  if(busy||!confirmed)return;
  busy=true;
  const creating=confirmed.error==='empty';
  action.hidden=true;
  cancel.disabled=true;
  cancel.textContent='处理中…';
  dialog.setAttribute('aria-busy','true');
  title.textContent=creating?'正在生成日志':'正在重建日志';
  detail.textContent='正在读取本地记录、核对截图并更新同步进度，请稍候。';
  try{
   const result=await request('tools/call',{name:'rebuild_shiye_log',arguments:{revision:confirmed.revision}},90000);
   const data=result.structuredContent??JSON.parse(result.content[0].text);
   if(data.error){
    title.textContent='操作未完成';
    detail.textContent=data.error;
   }else{
    title.textContent=creating?'日志已生成':'重建完成';
    detail.textContent=data.filename+'\n'+data.count+' 轮对话 · '+data.images+' 张图片 · '+(data.elapsed/1000).toFixed(2)+' 秒'+
     (data.missing?'\n有 '+data.missing+' 处图片未能恢复，请检查日志。':'')+
     (data.backup?'\n\n原日志备份\n会话日志/'+data.backup:'');
   }
  }catch{
   title.textContent='未能确认操作结果';
   detail.textContent='请求可能未获授权、超时或连接中断。请先刷新检查日志，再决定是否重试。';
  }finally{
   confirmed=null;
   cancel.textContent='完成';
   cancel.disabled=false;
   busy=false;
   dialog.removeAttribute('aria-busy');
   cancel.focus();
   show(creating?0:page);
  }
 };
 return {reset,bind,empty};
})();
