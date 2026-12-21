const $=id=>document.getElementById(id);
const still=matchMedia('(prefers-reduced-motion: reduce)').matches;
let seed=9782;
const random=()=> (seed=seed*16807%2147483647)/2147483647;
for(let i=0;i<196;i++){
 const point=document.createElementNS('http://www.w3.org/2000/svg','circle');
 const x=random()*580, y=random()*238;
 if(y<52&&(x<192||x>463))continue;
 for(const [k,v] of Object.entries({cx:x,cy:y,r:random()**3*1.13+.32,opacity:.25+random()*.7,fill:i%4?'#ebeaff':'#bdb6ff'}))point.setAttribute(k,v);
 if(!still&&i%6===0)point.animate([{opacity:.12},{opacity:1},{opacity:.12}],{duration:2500+random()*3200,iterations:Infinity});
 $('stars').append(point);
}
const route=$('orbit'),len=route.getTotalLength();
const pos=s=>route.getPointAtLength((s+len)%len);
function frame(ms){
 const t=(ms/13500+.215)%1;
 const s=(t+Math.sin(t*4*Math.PI)*.042)*len;
 const a=pos(s-1),b=pos(s+1),p=pos(s);
 const angle=Math.atan2(b.y-a.y,b.x-a.x)*180/Math.PI;
 $('flight').setAttribute('transform','translate('+p.x+' '+p.y+') rotate('+angle+')');
 if(!still)requestAnimationFrame(frame);
}
frame(0);
if(still)$('space').pauseAnimations();

// One 16-second flight. Each layer wraps only while it is beyond the viewBox.
const ns='http://www.w3.org/2000/svg';
function add(parent,tag,attr){
 const node=document.createElementNS(ns,tag);
 for(const [key,v] of Object.entries(attr))node.setAttribute(key,v);
 parent.append(node);return node;
}
const clouds=[
 [28,133,.87,.84],[534,86,.72,.83],[423,119,.45,.53],[172,169,.44,.72],
 [294,203,.57,.55],[573,192,1.15,.95],[86,223,1.49,.9],[484,242,1.22,.89],
 [-70,231,1.54,1],[644,228,1.64,1]
].map(([x,y,s,o],i)=>({x,y,s,node:add($(i<5?'far':'near'),'use',{href:'#puff',opacity:o})}));
const air=Array.from({length:27},(_,i)=>({
 x:random(),y:65+random()*139,n:4+Math.floor(random()*5),len:25+random()*57,
 node:add($('wind'),'path',{stroke:'url(#stream)','stroke-width':.9+random()*1.6,'stroke-linecap':'round',fill:'none'})
}));
const flock=Array.from({length:6},(_,i)=>{
 const node=add($('birds'),'g',{fill:'#325581'});
 const wing=add(node,'path',{});
 add(node,'path',{d:'M-10-1L-5 0Q0 -3 6-2L11 0 6 1Q2 4-4 2L-10 3-7 1Z'});
 return {node,wing,i};
});
function smooth(a,b,t){const p=Math.min(1,Math.max(0,(t-a)/(b-a)));return p*p*(3-2*p)}
const tau=2*Math.PI;
function sky(t){
 const speed=smooth(4.3,6.8,t)*(1-smooth(8.6,10.9,t));
 const travel=.16*t/16+.84*smooth(4.25,10.95,t);
 const wave=t/16*tau;
 const dx=294+6*Math.sin(wave*2)-43*speed;
 const dy=136+5*Math.sin(wave*3)-13*speed;
 $('plane').setAttribute('transform','translate('+dx+' '+dy+') rotate('+(2*Math.sin(wave*2)+6*speed)+')');
 $('prop').setAttribute('transform','scale(1 '+Math.cos(tau*(4*t+51*smooth(4.25,10.95,t)))+')');
 clouds.forEach(({node,x,y,s},i)=>{
   const distance=10*t+(880+280*s-x)*smooth(4.3,8.3,t);
   const back=10*(t-16)+x-(x+360)*(1-smooth(12.45+i*.12,15.88,t));
   const px=t<11?x+distance:back;
   node.setAttribute('transform','translate('+px+' '+(y+3*Math.sin(2*wave+i))+') scale('+s+')');
 });
 air.forEach(({node,x,y,len,n},i)=>{
   const z=1100*((x+n*travel)%1)-320;
   const l=len*(.55+speed*2.3);
   node.setAttribute('d','M'+z+' '+y+'q'+l/2+' '+(speed?1:2)+' '+l+' 0');
   node.setAttribute('opacity',i<9?.5+.38*speed:.85*speed);
 });
 const second=t>9;
 const birdTime=t-(second?10.1:.88);
 flock.forEach(({node,wing,i})=>{
   const x=-30+birdTime*265-i*39;
   const y=(second?88:80)+[0,-14,12,-22,23,5][i]+8*Math.sin(x/84+i*.28);
   const b=Math.sin(tau*3.1*birdTime+i*1.8)*9;
   const s=[.96,.68,.9,.54,.69,.6][i];
   node.setAttribute('transform','translate('+x+' '+y+') scale('+s+')');
   wing.setAttribute('d','M-3 1 Q-5 '+b+' -12 '+(b*1.3)+' Q-4 '+(b-4)+' 1 -1 Q5 '+(b-4)+' 10 '+b+' Q5 '+(b+1)+' 3 1Z');
 });
}
let start=performance.now();
function fly(now){
 if(document.documentElement.classList.contains('day'))sky(still?2.5:((now-start)/1000+2.32)%16);
 if(!still)requestAnimationFrame(fly);
}
const mode=$('mode');
const root=document.documentElement;
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
let switching=false,requestedDay=root.classList.contains('day');
function applyTheme(day){
 root.classList.toggle('day',day);
 mode.setAttribute('aria-checked',String(day));
 mode.title=day?'切换到星河远航':'切换到晴空漫游';
 start=performance.now();sky(2.32);
}
async function changeTheme(){
 if(switching)return;
 switching=true;
 try{
  // Multiple clicks during a reveal coalesce into the last requested state.
  while(requestedDay!==root.classList.contains('day')){
   const day=requestedDay;
   if(reducedMotion.matches||!document.startViewTransition||!CSS.supports('view-transition-name: shortcuts')){
    applyTheme(day);
    break;
   }
   const button=mode.getBoundingClientRect();
   const tools=document.querySelector('.tools').getBoundingClientRect();
   const x=button.left+button.width/2,y=button.top+button.height/2;
   const reach=Math.hypot(Math.max(x,innerWidth-x),Math.max(y,innerHeight-y))+2;
   for(const [key,v] of Object.entries({'origin-x':x,'origin-y':y,'tools-x':x-tools.left,'tools-y':y-tools.top,reach})){
    root.style.setProperty('--'+key,v+'px');
   }
   try{
    const transition=document.startViewTransition(()=>applyTheme(day));
    transition.ready.catch(()=>{});
    // On some hosts a viewport resize cancels the animation without settling finished.
    let timer;
    try{
     await Promise.race([transition.finished,new Promise(resolve=>{
      timer=setTimeout(()=>{transition.skipTransition();resolve()},1250);
     })]);
    }finally{clearTimeout(timer)}
    if(root.classList.contains('day')!==day)applyTheme(day);
   }catch{
    if(root.classList.contains('day')!==day)applyTheme(day);
   }
  }
 }finally{switching=false}
}
mode.onclick=()=>{requestedDay=!requestedDay;changeTheme()};
fly(start);

// Only the host can identify the thread. Never pass a project path or ID from the UI.
const pending=new Map();
let serial=0,page=0,size=10,ready=false,readingOrder='asc',pendingReading=null;
function applyReading(){
 if(!pendingReading)return;
 const prefs=pendingReading;
 pendingReading=null;
 $('size').value=prefs.pageSize;
 readingOrder=prefs.order;
 return prefs.startPage==='last';
}
const send=body=>parent.postMessage({jsonrpc:'2.0',...body},'*');
function request(method,params,timeout=12000){
 const id=++serial;
 return new Promise((resolve,reject)=>{
  const timer=setTimeout(()=>{pending.delete(id);reject()},timeout);
  pending.set(id,m=>{
   clearTimeout(timer);
   if(m.error||m.result?.isError)reject();else resolve(m.result);
  });
  send({id,method,params});
 });
}
function onHost(event){
 const m=event.data;
 if(event.source!==parent||m?.jsonrpc!=='2.0')return;
 if(m.method==='ui/resource-teardown'){
  gallery.clear();
  window.removeEventListener('message',onHost);
  send({id:m.id,result:{}});
 }else if(!m.method&&pending.has(m.id)){
  pending.get(m.id)(m);
  pending.delete(m.id);
 }
}
async function read(args){
 const result=await request('tools/call',{name:'read_shiye',arguments:args},60000);
 return result.structuredContent??JSON.parse(result.content[0].text);
}
function card(row,filter){
 const query=filter?.query||'';
 const node=$('card').content.firstElementChild.cloneNode(true);
 node.dataset.turn=row.n;
 const details=node.querySelector('details');
 const [q,a]=details.querySelectorAll('.body');
 const preview=node.querySelector('.preview');
 for(const [i,text] of [row.question,row.answer].entries()){
  if(!text)continue;
  const line=details.querySelectorAll('.row')[i].cloneNode(true);
  const label=query?searchUI.snippet(text,query):reader.summary(i===0&&row.images?text.replaceAll('〔截图〕',''):text);
  if(!label&&row.images)continue;
  line.querySelector('.body').textContent=label;
  if(query)searchUI.highlight(line.querySelector('.body'),query);
  preview.append(line);
 }
 preview.onclick=()=>{details.open=true};
 const heading=node.querySelector('b');
 heading.textContent='第 '+row.n+' 轮';
 if(row.images){
  const badge=document.createElement('small');
  badge.className='shot-count';
  badge.textContent=row.images+' 张图片';
  heading.after(badge);
 }
 if(filter)searchUI.decorate(node,row);
 a.parentElement.hidden=true;
 let loaded=false,loading=false;
 node.loadTurn=async()=>{
  if(!details.open||loaded||loading)return;
  loading=true;
  q.textContent='正在读取全文…';
  try{
   const data=await read({number:row.n});
   if(!data.turn)throw Error();
   if(!node.isConnected)return;
   gallery.render(q,data.turn);
   a.parentElement.hidden=!data.turn.answer;
   if(data.turn.answer)reader.render(a,data.turn.answer);
   if(query){
    if(filter.role!=='ai')searchUI.highlight(q,query);
    if(filter.role!=='user')searchUI.highlight(a,query);
   }
   loaded=true;
  }catch{
   q.textContent='全文读取失败，请收起后重试。';
  }finally{loading=false}
 };
 details.ontoggle=node.loadTurn;
 return node;
}
function notice(text){
 const p=document.createElement('p');
 p.className='notice';
 p.textContent=text;
 $('records').replaceChildren(p);
}
let viewId=0;
function offerLoad(data,target){
 gallery.clear();
 $('title').textContent=data.title||'当前会话';
 document.querySelector('.meta').hidden=true;
 $('find').disabled=$('quickFind').disabled=true;
 $('page').textContent=$('pages').textContent='–';
 $('records').inert=false;
 $('records').replaceChildren($('loadPrompt').content.cloneNode(true));
 if(!data.revision)$('records').querySelector('small').textContent='本地日志暂不可访问，仍可从会话历史阅读。';
 const load=$('loadHistory');
 load.onclick=()=>{
  load.disabled=true;
  load.textContent='正在加载…';
  show(target,false,null,true);
 };
 $('refresh').textContent='刷新';
}
async function show(target,reposition=false,restore=null,manual=false){
 const id=++viewId;
 rebuildUI.reset();
 exportUI.bind(null);
 const filter=searchUI.filter();
 const bar=document.querySelector('.pagination');
 const pinned=reposition&&bar.getBoundingClientRect().top<=1;
 const meta=document.querySelector('.meta');
 for(const id of ['refresh','size','prev','next'])$(id).disabled=true;
 $('refresh').textContent='读取中';
 try{
  if(parent===window)throw Error('thread');
  if(!ready){
   await request('ui/initialize',{protocolVersion:'2026-01-26',
    appInfo:{name:'shiye-logs',version:'__VERSION__'},appCapabilities:{}});
   send({method:'ui/notifications/initialized',params:{}});
   ready=true;
   try{
    const prefs=await settingsUI.readPrefs();
    if(prefs.revision)pendingReading=prefs;
   }catch{} // A settings failure should not prevent reading existing logs.
  }
  if(id!==viewId)return;
  if(!searchUI.active()&&pendingReading){
   target=applyReading()?'last':0;
   restore=null;
  }
  $('openSettings').disabled=false;
  const data=await read({page:target==='last'?0:target,lastPage:target==='last',
   pageSize:Number($('size').value),order:readingOrder,
   ...(manual?{manual:true}:{}),...(restore?.target?{targetTurn:restore.target}:{}),...filter});
  if(id!==viewId)return;
  rebuildUI.bind(data);
  exportUI.bind(data);
  if(data.error==='empty')return offerLoad(data,target);
  if(data.error)throw Error(data.error);
  $('find').disabled=$('quickFind').disabled=false;
  page=data.page;
  size=data.pageSize;
  const pages=Math.ceil((data.hits??data.total)/size);
  gallery.clear();
  searchUI.report(data);
  $('title').textContent=data.title;
  $('count').textContent=data.total+' 轮对话';
  $('images').textContent=data.images+' 张图片';
  $('updated').textContent=data.updated+' 更新';
  meta.hidden=false;
  $('page').textContent=pages?page+1:0;
  $('pages').textContent=pages;
  $('prev').disabled=page===0;
  $('next').disabled=page+1>=pages;
  $('size').disabled=!pages;
  $('records').replaceChildren(...data.rows.map(row=>card(row,filter)));
  if(!pages)notice(filter?'没有找到匹配的对话，试试其他关键词或筛选条件。':'本次会话还没有已结束的对话。');
  $('refresh').textContent='刷新';
  if(restore)await searchUI.restore(restore,id);
  else if(pinned)window.scrollBy(0,$('records').getBoundingClientRect().top-bar.offsetHeight);
 }catch(error){
  if(id!==viewId)return;
  gallery.clear();
  $('records').inert=false;
  if(filter)$('stats').textContent='搜索失败，请重试';
  meta.hidden=true;
  $('page').textContent=$('pages').textContent='–';
  $('find').disabled=$('quickFind').disabled=true;
  $('title').textContent='暂时无法读取';
  notice(error.message==='thread'?'请从 Codex 当前会话的侧边栏打开拾页。':'无法读取本机会话历史，请检查源记录和插件连接后重试。');
  $('refresh').textContent='重试';
 }finally{if(id===viewId)$('refresh').disabled=false}
}
$('prev').onclick=()=>show(page-1,true);
$('next').onclick=()=>show(page+1,true);
$('size').onchange=()=>show(Math.floor(page*size/Number($('size').value)),true);
$('refresh').onclick=()=>show(page);
window.addEventListener('message',onHost);
