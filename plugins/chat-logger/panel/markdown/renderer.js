// Offline reader. Only expanded cards create a rich DOM.
const reader=(()=>{
 const md=window.markdownit?.({html:false,breaks:true,maxNesting:32});
 const flat=s=>s.replace(/^\s*(?:#{1,6}\s+|>\s*|[-+*]\s+|\d+\.\s+|`{3}\w*)/gm,'')
  .replace(/!?\[([^\]]*)\]\([^)]*\)/g,'$1').replace(/\*\*|~~|__|`/g,'').replace(/\s+/g,' ').trim();
 if(!md)return {summary:flat,render:(el,s)=>{el.textContent=s}};
 md.validateLink=url=>/^https?:\/\//i.test(url);
 md.renderer.rules.image=()=> '〔图片〕';
 // Only text tokens are eligible for math. Code spans and fences stay literal.
 md.inline.ruler.before('escape','formula',(state,silent)=>{
  const {src,pos}=state;
  const pair=src.slice(pos,pos+2);
  const endMark=pair==='\\('? '\\)':pair==='\\['?'\\]':pair==='$$'?'$$':src[pos]==='$'?'$':null;
  if(!endMark)return false;
  const start=pos+endMark.length;
  if(endMark==='$'&&/\s/.test(src[start]))return false;
  const part=src.slice(start,start+4098);
  let end=part.indexOf(endMark);
  while(end>0&&part[end-1]==='\\'&&endMark==='$')end=part.indexOf('$',end+1);
  if(end<=0||end>4096)return false;
  const formula=part.slice(0,end);
  if(endMark==='$'&&(/\n|\s$/.test(formula)||/\d/.test(part[end+1])))return false;
  if(!silent){
   const token=state.push('formula','',0);
   token.content=formula;
   token.block=endMark==='$$'||endMark==='\\]';
  }
  state.pos=start+end+endMark.length;
  return true;
 });
 md.renderer.rules.formula=(tokens,i)=>{
  const t=tokens[i];
  return '<span class="'+(t.block?'equation':'formula')+'">'+md.utils.escapeHtml(t.content)+'</span>';
 };
 for(const tag of ['th','td']){
  md.renderer.rules[tag+'_open']=(tokens,i)=>{
   const align=tokens[i].attrGet('style')?.split(':')[1]?.trim();
   return ['center','right','left'].includes(align)?'<'+tag+' class="align-'+align+'">':'<'+tag+'>';
  };
 }
 function summary(text){
  try{
   const words=[];
   for(const t of md.parse(text,{})){
    if(t.type==='inline'){
     words.push(t.children.map(c=>c.type==='image'?'〔图片〕':c.type.endsWith('break')?' ':c.content).join(''));
    }else if(t.type==='fence'||t.type==='code_block')words.push(t.content);
   }
   return words.join(' ').replace(/\s+/g,' ').trim()||flat(text);
  }catch{return flat(text)}
 }
 async function copy(btn,source,code){
  let ok=false;
  try{await navigator.clipboard.writeText(source);ok=true}
  catch{
   const area=document.createElement('textarea');
   area.value=source;
   area.style.cssText='position:fixed;top:0;opacity:0';
   document.body.append(area);
   try{area.select();ok=document.execCommand('copy')}catch{}finally{area.remove()}
   btn.focus({preventScroll:true});
  }
  if(!ok){
   const range=document.createRange();
   range.selectNodeContents(code);
   const selection=getSelection();
   selection.removeAllRanges();
   selection.addRange(range);
  }
  btn.textContent=ok?'已复制':'已选中，请手动复制';
  clearTimeout(btn.timer);
  btn.timer=setTimeout(()=>btn.textContent='复制',2200);
 }
 function enhanceCode(code){
  const source=code.textContent;
  const lang=code.className.match(/^language-(\S+)/)?.[1]||'';
  const bar=document.createElement('div');
  bar.className='codebar';
  const button=document.createElement('button');
  button.textContent='复制';
  button.setAttribute('aria-live','polite');
  button.onclick=()=>copy(button,source,code);
  bar.append(lang||'纯文本',button);
  const frame=document.createElement('div');
  frame.className='snippet';
  const pre=code.parentElement;
  pre.replaceWith(frame);
  frame.append(bar,pre);
  try{
   if(source.length<=32000&&lang&&hljs.getLanguage(lang)){
    const highlighted=hljs.highlight(source,{language:lang,ignoreIllegals:true}).value;
    const safe=DOMPurify.sanitize(highlighted,{ALLOWED_TAGS:['span'],ALLOWED_ATTR:['class'],RETURN_DOM_FRAGMENT:true});
    if(safe.textContent===source)code.replaceChildren(safe);
   }
  }catch{/* Keep the plain code and its copy action. */}
 }
 function enhanceMath(el){
  try{
   const output=katex.renderToString(el.textContent,{
    displayMode:el.classList.contains('equation'),output:'mathml',
    trust:false,strict:'error',maxSize:10,maxExpand:300,throwOnError:true
   });
   const safe=DOMPurify.sanitize(output,{USE_PROFILES:{mathMl:true},FORBID_ATTR:['href','style','src','xlink:href'],RETURN_DOM_FRAGMENT:true});
   const math=safe.querySelector('math');
   if(math){
    math.querySelectorAll('annotation').forEach(n=>n.remove());
    el.replaceChildren(math);
   }
  }catch{/* Keep invalid TeX readable. */}
 }
 function render(el,text){
  try{
   if(text.length>250000)throw Error('plain text');
   const fragment=DOMPurify.sanitize(md.render(text),{
    RETURN_DOM_FRAGMENT:true,ALLOW_DATA_ATTR:false,
    ALLOWED_TAGS:'p br strong em s hr h1 h2 h3 h4 h5 h6 ol ul li blockquote pre code table thead tbody tr th td span a'.split(' '),
    ALLOWED_ATTR:['class','start','href','title']
   });
   for(const link of fragment.querySelectorAll('a')){
    if(!/^https?:\/\//i.test(link.getAttribute('href')||'')){link.removeAttribute('href');continue}
    link.target='_blank';
    link.rel='noopener noreferrer';
    link.onclick=e=>{e.preventDefault();request('ui/open-link',{url:link.href}).catch(()=>copyLink(link))};
   }
   for(const li of fragment.querySelectorAll('li')){
    const child=li.firstElementChild?.tagName==='P'?li.firstElementChild:li;
    const t=child.firstChild;
    if(t?.nodeType!==3||!/^\[[ xX]\]\s/.test(t.data))continue;
    const box=document.createElement('input');
    box.type='checkbox';box.disabled=true;box.checked=t.data[1]!==' ';
    t.deleteData(0,4);child.prepend(box);li.className='task';
   }
   fragment.querySelectorAll('pre>code').forEach(enhanceCode);
   fragment.querySelectorAll('.formula,.equation').forEach(enhanceMath);
   el.replaceChildren(fragment);
   el.classList.add('md');
  }catch{el.classList.remove('md');el.textContent=text}
 }
 function copyLink(link){
  const button=document.createElement('button');
  button.textContent='复制链接';
  button.onclick=()=>copy(button,link.href,link);
  link.replaceWith(link.href+' ',button);
 }
 return {summary,render};
})();
