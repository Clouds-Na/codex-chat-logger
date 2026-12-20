// The panel owns the dialog and page cache. No path or thread ID comes from markup.
const gallery=(()=>{
 const by=id=>document.getElementById(id);
 const dialog=by('viewer'),stage=by('stage'),full=by('full');
 const cache=new Map();
 let generation=0,group=[],current=0,revision=0;
 let zoom=1,x=0,y=0,drag=null;
 const messages={large:'图片超过 16 MiB',missing:'找不到原图',invalid:'图片校验失败'};
 const failure=e=>messages[e?.message]||'图片加载失败';
 async function source(item){
  const key=item.n+':'+item.index;
  if(cache.has(key))return cache.get(key);
  const task=fetchParts(item);
  cache.set(key,task);
  try{return await task}
  catch(e){if(cache.get(key)===task)cache.delete(key);throw e}
 }
 async function fetchParts(item){
  let parts=1,mime,digest;
  const chunks=[];
  for(let part=0;part<parts;part++){
   if(generation!==item.generation)throw Error('expired');
   const res=await request('tools/call',{name:'read_shiye_image',
    arguments:{number:item.n,index:item.index,part}});
   const data=res.structuredContent;
   if(!data||data.error)throw Error(data?.error);
   if(part===0)({mime,parts,digest}=data);
   if(!/^image\/(png|jpeg|gif|webp)$/.test(mime)||!Number.isInteger(parts)||parts<1||parts>22||
      data.digest!==digest||data.mime!==mime||data.parts!==parts||!data.chunk)throw Error('invalid');
   chunks.push(data.chunk);
  }
  const image=new Image();
  image.src='data:'+mime+';base64,'+chunks.join('');
  await image.decode();
  return image.src;
 }
 async function thumbnail(item){
  const button=item.button;
  if(item.busy||item.ready||!button.isConnected||!button.closest('details').open)return;
  item.busy=true;
  button.className='shot waiting';
  button.textContent='加载图片…';
  button.disabled=true;
  try{
   const src=await source(item);
   if(item.generation!==generation)return;
   const img=new Image();
   img.alt='第 '+item.n+' 轮 · 图片 '+item.index;
   img.src=src;
   button.replaceChildren(img);
   button.className='shot ready';
   button.title='点击放大';
   item.ready=true;
  }catch(e){
   button.className='shot failed';
   button.textContent=failure(e)+' · 点击重试';
  }finally{button.disabled=false;item.busy=false}
 }
 const watch=new IntersectionObserver(entries=>{
  for(const entry of entries)if(entry.isIntersecting){
   const item=entry.target.shot;
   if(!entry.target.closest("details")?.open)continue;
   watch.unobserve(entry.target);
   thumbnail(item);
  }
 },{rootMargin:'180px'});
 function render(body,turn){
  if(!turn.images||!turn.sections?.length){reader.render(body,turn.question);return}
  const items=[];
  body.replaceChildren();
  body.classList.add('illustrated');
  turn.sections.forEach((text,i)=>{
   if(text.trim()){
    const block=document.createElement('div');
    reader.render(block,text.trim());
    body.append(block);
   }
   if(i>=turn.images)return;
   const button=document.createElement('button');
   const item={n:turn.n,index:i+1,button,generation};
   items.push(item);
   button.shot=item;
   button.className='shot waiting';
   button.textContent='加载图片…';
   button.onclick=()=>item.ready?open(items,i):thumbnail(item);
   body.append(button);
   watch.observe(button);
  });
 }
 function paint(){
  const limitX=Math.max(0,(full.offsetWidth*zoom-stage.clientWidth)/2);
  const limitY=Math.max(0,(full.offsetHeight*zoom-stage.clientHeight)/2);
  x=Math.min(limitX,Math.max(-limitX,x));
  y=Math.min(limitY,Math.max(-limitY,y));
  full.style.transform='translate('+x+'px,'+y+'px) scale('+zoom+')';
  full.classList.toggle('movable',zoom>1);
  by('scale').textContent=Math.round(zoom*100)+'%';
  by('minus').disabled=full.hidden||zoom<=1;
  by('plus').disabled=full.hidden||zoom>=10;
 }
 function reset(){zoom=1;x=y=0;drag=null;paint()}
 function resize(factor,px=0,py=0){
  if(full.hidden)return;
  const next=Math.max(1,Math.min(10,zoom*factor));
  x=px+(x-px)*next/zoom;y=py+(y-py)*next/zoom;
  zoom=next;paint();
 }
 async function select(i){
  if(i<0||i>=group.length)return;
  const id=++revision,item=group[i];
  current=i;
  by('position').textContent='第 '+item.n+' 轮　 '+(i+1)+' / '+group.length;
  by('backward').disabled=i===0;
  by('forward').disabled=i===group.length-1;
  full.hidden=true;
  reset();
  by('feedback').textContent='加载图片…';
  try{
   const src=await source(item);
   if(id!==revision)return;
   full.src=src;
   full.alt='图片 '+(i+1);
   await full.decode();
   if(id!==revision)return;
   full.hidden=false;
   by('feedback').textContent='';
   paint();
  }catch(e){if(id===revision)by('feedback').textContent=failure(e)}
 }
 function open(items,i){
  group=items;
  dialog.showModal();
  select(i);
 }
 function close(){
  revision++;
  group=[];drag=null;
  full.removeAttribute('src');
  full.hidden=true;
  if(dialog.open)dialog.close();
 }
 by('dismiss').onclick=close;
 dialog.oncancel=e=>{e.preventDefault();close()};
 dialog.onclick=e=>{if(e.target===dialog||e.target===stage)close()};
 by('forward').onclick=()=>select(current+1);
 by('backward').onclick=()=>select(current-1);
 by('plus').onclick=()=>resize(1.25);
 by('minus').onclick=()=>resize(.8);
 by('scale').onclick=reset;
 full.ondblclick=reset;
 dialog.onkeydown=e=>{
  if(e.key==='ArrowRight'||e.key==='ArrowLeft'){
   e.preventDefault();select(current+(e.key==='ArrowRight'?1:-1));
  }
 };
 stage.addEventListener('wheel',e=>{
  e.preventDefault();
  const r=stage.getBoundingClientRect();
  resize(e.deltaY<0?1.2:1/1.2,e.clientX-r.left-r.width/2,e.clientY-r.top-r.height/2);
 },{passive:false});
 full.onpointerdown=e=>{
  if(zoom<=1||e.button!==0)return;
  drag={id:e.pointerId,x:e.clientX-x,y:e.clientY-y};
  full.setPointerCapture(e.pointerId);
 };
 full.onpointermove=e=>{
  if(drag?.id!==e.pointerId)return;
  x=e.clientX-drag.x;y=e.clientY-drag.y;paint();
 };
 full.onlostpointercapture=()=>{drag=null};
 new ResizeObserver(()=>{if(dialog.open)paint()}).observe(stage);
 return {render,clear(){
  generation++;
  watch.disconnect();
  cache.clear();
  if(dialog.open)close();
 }};
})();
