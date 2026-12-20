// Keep navigation local to this panel. No query history is written to disk.
const searchUI=(()=>{
 const finder=$('finder'),input=$('query'),photos=$('photos'),back=$('returnHits');
 const roles=[...$('roles').querySelectorAll('button')];
 let origin=null,results=null,timer,composing=false;
 const filter=()=>finder.hidden?null:{
  query:input.value.trim(),
  role:roles.find(b=>b.getAttribute('aria-pressed')==='true').dataset.role,
  imagesOnly:photos.getAttribute('aria-pressed')==='true'
 };
 function snapshot(){
  const opened=[...$('records').querySelectorAll('details[open]')].map(d=>Number(d.parentElement.dataset.turn));
  return {page,size,opened,scroll:window.scrollY};
 }
 async function restore(state,id){
  const cards=[...$('records').querySelectorAll('article')];
  const toOpen=cards.filter(c=>state.opened.includes(Number(c.dataset.turn)));
  await Promise.all(toOpen.map(c=>{
   c.querySelector('details').open=true;
   return c.loadTurn();
  }));
  if(viewId!==id)return;
  if(state.target){
   const focus=toOpen[0];
   if(!focus)return;
   focus.classList.add('located');
   focus.querySelector('summary').focus({preventScroll:true});
   focus.scrollIntoView({block:'start'});
  }else window.scrollTo(0,state.scroll);
 }
 function layout(){
  const active=!!origin&&!results;
  finder.hidden=!active;
  $('find').setAttribute('aria-expanded',String(active));
  back.hidden=!results;
  $('quickFind').hidden=!!results;
  $('listTitle').hidden=!!results;
  $('listTitle').textContent=active?'搜索结果':'对话记录';
  $('listTitle').classList.toggle('jump-search',active);
  $('clearQuery').hidden=!input.value;
 }
 function selectRole(role){
  for(const b of roles)b.setAttribute('aria-pressed',String(b===role));
 }
 function focusInput(){
  input.focus({preventScroll:true});
  finder.scrollIntoView({block:'nearest'});
 }
 function open(){
  if(results){returnResults();return}
  if(origin){focusInput();return}
  origin=snapshot();
  layout();
  focusInput();
  show(0);
 }
 function close(){
  clearTimeout(timer);
  composing=false;
  const state=origin;
  origin=results=null;
  input.value='';
  selectRole(roles[0]);
  photos.setAttribute('aria-pressed','false');
  layout();
  $('size').value=state.size;
  $('find').focus({preventScroll:true});
  show(state.page,false,state);
 }
 function context(number){
  if(!origin||results||$('records').inert)return;
  results=snapshot();
  layout();
  show(Math.floor((number-1)/size),false,{opened:[number],target:number});
 }
 function returnResults(){
  const state=results;
  results=null;
  layout();
  $('size').value=state.size;
  show(state.page,false,state);
 }
 function invalidate(){
  clearTimeout(timer);
  viewId++;
  $('records').inert=true;
  $('stats').textContent='搜索中…';
  for(const id of ['size','next','prev','refresh'])$(id).disabled=true;
 }
 function schedule(delay){
  invalidate();
  $('clearQuery').hidden=!input.value;
  if(!composing)timer=setTimeout(()=>show(0),delay);
 }
 function report(data){
  $('records').inert=false;
  if(finder.hidden)return;
  const count=(data.hits??data.total)+' 轮';
  $('stats').textContent=input.value.trim()?count+'对话 · '+data.occurrences+' 处匹配':count+'对话';
 }
 function snippet(text,query){
  // If a match lives in Markdown syntax (e.g. a URL), retain the source excerpt.
  const plain=reader.summary(text);
  return plain.toLowerCase().includes(query.toLowerCase())?plain:text;
 }
 function highlight(el,query){
  const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
  const nodes=[];
  while(walker.nextNode()){
   const t=walker.currentNode;
   if(!t.parentElement.closest('math,button,.codebar,.equation,.formula,mark'))nodes.push(t);
  }
  // Literal text only. Leave existing markup, syntax highlighting and event handlers intact.
  const lower=query.toLowerCase();
  for(const t of nodes){
   const raw=t.data,body=raw.toLowerCase();
   let from=0,index=body.indexOf(lower);
   if(index<0)continue;
   const parts=document.createDocumentFragment();
   while(index>=0){
    const mark=document.createElement('mark');
    mark.textContent=raw.slice(index,index+query.length);
    parts.append(raw.slice(from,index),mark);
    from=index+query.length;
    index=body.indexOf(lower,from);
   }
   parts.append(raw.slice(from));
   t.replaceWith(parts);
  }
 }
 function decorate(node,row){
  const line=document.createElement('div');
  line.className='match-actions';
  const link=document.createElement('button');
  link.textContent='查看上下文 ›';
  link.onclick=()=>context(row.n);
  line.append(row.matches?row.matches+' 处匹配':'',link);
  node.append(line);
 }
 $('quickFind').onclick=open;
 $('find').onclick=()=>finder.hidden?open():close();
 $('leave').onclick=close;
 $('clearQuery').onclick=()=>{input.value='';composing=false;focusInput();schedule(0)};
 $('listTitle').onclick=()=>{if(!finder.hidden)focusInput()};
 back.onclick=returnResults;
 roles.forEach(b=>b.onclick=()=>{selectRole(b);schedule(0)});
 photos.onclick=()=>{
  photos.setAttribute('aria-pressed',String(!filter().imagesOnly));
  schedule(0);
 };
 input.addEventListener('compositionstart',()=>{composing=true;invalidate()});
 input.addEventListener('compositionend',()=>{composing=false;if(!finder.hidden)schedule(250)});
 input.oninput=e=>{if(!e.isComposing&&!finder.hidden)schedule(250)};
 document.addEventListener('keydown',e=>{
  if(e.isComposing||composing||$('viewer').open||$('rebuildDialog').open)return;
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='f'&&!$('find').disabled){
   e.preventDefault();open();
  }else if(e.key==='Escape'&&origin){
   e.preventDefault();
   if(results)returnResults();else close();
  }else if(e.key==='Enter'&&e.target===input){
   e.preventDefault();schedule(0);
  }
 });
 return {filter,report,restore,decorate,snippet,highlight};
})();
show(0);
