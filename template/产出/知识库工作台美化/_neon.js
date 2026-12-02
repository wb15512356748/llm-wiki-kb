(function(){
"use strict";
const D=window.KB_DATA;
const $=function(id){return document.getElementById(id);};
const content=$("content"),main=$("main"),nav=$("nav"),searchInput=$("searchInput");
// 搜索表在启动时构建一次。2026-11-06 起来源改为 page.body（HTML）经 plainText 提取，
// 不再让 Python 侧同时塞一份 raw 纯文本——同一份内容存两遍，既占体积又没有第二种用途。
const SEARCH=(D.index||[]).map(function(it){
  const pg=D.page[it.id]||{};
  // 存原文大小写：snippet 要按原样显示片段。小写只在比较时临时转换，
  // 否则英文内容在结果片段里会被压成全小写（2026-11-06 踩过）。
  return {id:it.id,title:it.t||"",path:it.id,text:plainText(pg.body||"")};
});
const reduced=window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const DEFAULTS={logo:"NEXUS",subtitle:"KNOWLEDGE OPERATING SYSTEM",lines:["LINKING LOCAL KNOWLEDGE CORE","INDEXING MARKDOWN DOCUMENTS","CALIBRATING NEON INTERFACE","ACCESS GRANTED / WELCOME BACK"],duration:1800,mediaDuration:3000,mediaFit:"cover",theme:"graphite"};
const THEME_IDS=["graphite","mist","ember","matrix","cyan","magenta","violet"];
const colorMap={ok:"#55f6a9",amb:"#ffc857",red:"#ff647c",ph:"#a895ff",dim:"#526277",none:"#7f90a6"};
let settings=loadSettings();
let state={active:"overview",status:"all",navCollapsed:new Set(),events:[],paletteItems:[],paletteIndex:0,bootActive:false};
let searchTimer=null,bootFrame=null,bootHideTimer=null,mediaTimer=null,previousFocus=null,toastTimer=null;
let bootMedia={blob:null,url:"",name:"",type:""};let bootMode="terminal";

/* ---------- 兜底：未捕获错误必须看得见 ----------
   2026-11-06 代码体检加。本库踩过最贵的一次是「产物生成成功、页面全白、退出码 0」。
   本文件末尾是一长串顺序初始化（applySettings → renderLinks → renderLint → renderNav →
   routeFromHash），中间任何一步抛错，后面全部不执行，而用户只看到一张空页。
   所以：把错误挂到界面上，别让它只躺在控制台里。 */
function fatalBanner(msg){
  if(document.getElementById("fatalBanner"))return;
  const el=document.createElement("div");
  el.id="fatalBanner";
  el.style.cssText="position:fixed;left:0;right:0;bottom:0;z-index:99999;padding:10px 16px;"
    +"background:#3a0d15;color:#ffd9df;font:12px/1.6 ui-monospace,Consolas,monospace;"
    +"border-top:1px solid #ff647c;white-space:pre-wrap";
  el.textContent="工作台脚本出错，界面可能不完整："+msg
    +"\n处理：按 F12 看堆栈；或重跑 python _tools\\kb.py all 重新生成。";
  (document.body||document.documentElement).appendChild(el);
}
window.addEventListener("error",function(ev){fatalBanner(ev.message||"未知错误");});
window.addEventListener("unhandledrejection",function(ev){fatalBanner((ev.reason&&ev.reason.message)||"Promise 未处理");});

function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];});}
function fmtDate(ts){if(!ts)return "";const d=new Date(ts*1000);const p=function(n){return (n<10?"0":"")+n;};return p(d.getMonth()+1)+"-"+p(d.getDate());}
function safeGet(key){try{return localStorage.getItem(key);}catch(e){return null;}}
function safeSet(key,value){try{localStorage.setItem(key,value);}catch(e){}}
function loadSettings(){
  try{
    const raw=safeGet("kb.neon.settings");
    if(!raw)return Object.assign({},DEFAULTS);
    const value=JSON.parse(raw);
    return{
      logo:String(value.logo||DEFAULTS.logo).slice(0,24),
      subtitle:String(value.subtitle||DEFAULTS.subtitle).slice(0,48),
      lines:Array.isArray(value.lines)?value.lines.map(String).filter(Boolean).slice(0,4):DEFAULTS.lines.slice(),
      duration:Math.max(800,Math.min(6000,Number(value.duration)||DEFAULTS.duration)),
      mediaDuration:Math.max(1000,Math.min(15000,Number(value.mediaDuration)||DEFAULTS.mediaDuration)),
      mediaFit:value.mediaFit==="contain"?"contain":"cover",
      theme:THEME_IDS.indexOf(value.theme)>=0?value.theme:"graphite"
    };
  }catch(e){return Object.assign({},DEFAULTS);}
}
function persistSettings(){safeSet("kb.neon.settings",JSON.stringify(settings));}
function openMediaDB(){
  return new Promise(function(resolve,reject){
    if(!window.indexedDB){reject(new Error("IndexedDB unavailable"));return;}
    const req=indexedDB.open("kb-neon-assets",1);
    req.onupgradeneeded=function(){if(!req.result.objectStoreNames.contains("assets"))req.result.createObjectStore("assets");};
    req.onsuccess=function(){resolve(req.result);};req.onerror=function(){reject(req.error);};
  });
}
function mediaStoreRequest(mode,action){
  return openMediaDB().then(function(db){return new Promise(function(resolve,reject){
    const tx=db.transaction("assets",mode),req=action(tx.objectStore("assets"));
    req.onsuccess=function(){resolve(req.result);};req.onerror=function(){reject(req.error);};tx.oncomplete=function(){db.close();};
  });});
}
function updateMediaStatus(){
  const el=$("mediaStatus");if(!el)return;
  if(bootMedia.blob)el.textContent="已选择 "+bootMedia.name+"（"+(bootMedia.type.indexOf("video/")===0?"视频":"图片")+"）。当前为全屏媒体开场，不播放 Logo 与终端自检。";
  else el.textContent="未设置媒体时使用 Logo 与终端自检；设置图片或视频后将改为全屏媒体开场，两种模式互斥。媒体仅保存在本机浏览器中，不会上传，建议视频不超过 50 MB。";
}
function setBootMedia(record){
  if(bootMedia.url)URL.revokeObjectURL(bootMedia.url);
  if(record&&record.blob){bootMedia={blob:record.blob,url:URL.createObjectURL(record.blob),name:record.name||record.blob.name||"本地媒体",type:record.blob.type||record.type||""};}
  else bootMedia={blob:null,url:"",name:"",type:""};
  updateMediaStatus();
}
function loadBootMedia(){
  return mediaStoreRequest("readonly",function(store){return store.get("bootMedia");}).then(function(record){if(record)setBootMedia(record);}).catch(function(){/* file:// 下不可持久化时仍可使用当次选择的媒体 */});
}
function saveBootMedia(file){
  if(!file)return;
  if(!/^(image|video)\//.test(file.type)){toast("请选择图片或视频文件");return;}
  const record={blob:file,name:file.name,type:file.type,updated:Date.now()};setBootMedia(record);
  mediaStoreRequest("readwrite",function(store){return store.put(record,"bootMedia");}).then(function(){toast("媒体已保存在本机浏览器");logEvent("更新全屏开场媒体："+file.name);}).catch(function(){toast("媒体本次可用，但浏览器未能持久保存");});
  updateMediaStatus();
}
function clearBootMedia(){
  setBootMedia(null);$("configMedia").value="";
  mediaStoreRequest("readwrite",function(store){return store.delete("bootMedia");}).catch(function(){});
  toast("已恢复 Logo 与终端自检开场");logEvent("清除全屏开场媒体");
}
function applySettings(){
  document.documentElement.dataset.theme=settings.theme;
  $("bootMediaStage").style.setProperty("--media-fit",settings.mediaFit);
  $("bootLogo").textContent=settings.logo;$("bootLogo").dataset.text=settings.logo;
  $("bootSubtitle").textContent=settings.subtitle;
  $("brandTitle").textContent=settings.logo+" · 知识库";
  document.title=settings.logo+" // 知识库霓虹工作台";
  document.querySelectorAll("[data-theme-choice]").forEach(function(b){b.classList.toggle("active",b.dataset.themeChoice===settings.theme);});
  if(state.active==="overview"&&content.querySelector(".overview-grid"))renderOverview(false);
}
function fillConfig(){
  $("configLogo").value=settings.logo;$("configSubtitle").value=settings.subtitle;
  $("configLines").value=settings.lines.join("\n");$("configDuration").value=settings.duration;
  $("configMediaDuration").value=settings.mediaDuration;$("configMediaFit").value=settings.mediaFit;
  $("durationValue").textContent=(settings.duration/1000).toFixed(1)+" s";
  $("mediaDurationValue").textContent=(settings.mediaDuration/1000).toFixed(1)+" s";
  updateMediaStatus();
  document.querySelectorAll("[data-theme-choice]").forEach(function(b){b.classList.toggle("active",b.dataset.themeChoice===settings.theme);});
}
function readConfig(){
  const active=document.querySelector("[data-theme-choice].active");
  const lines=$("configLines").value.split(/\r?\n/).map(function(s){return s.trim();}).filter(Boolean).slice(0,4);
  return{
    logo:$("configLogo").value.trim().slice(0,24)||DEFAULTS.logo,
    subtitle:$("configSubtitle").value.trim().slice(0,48)||DEFAULTS.subtitle,
    lines:lines.length?lines:DEFAULTS.lines.slice(),
    duration:Math.max(800,Math.min(6000,Number($("configDuration").value)||DEFAULTS.duration)),
    mediaDuration:Math.max(1000,Math.min(15000,Number($("configMediaDuration").value)||DEFAULTS.mediaDuration)),
    mediaFit:$("configMediaFit").value==="contain"?"contain":"cover",
    theme:active?active.dataset.themeChoice:settings.theme
  };
}
function toast(message){
  clearTimeout(toastTimer);$("toast").textContent=message;$("toast").classList.add("show");
  toastTimer=setTimeout(function(){$("toast").classList.remove("show");},2200);
}
function timeNow(){return new Date().toLocaleTimeString("zh-CN",{hour12:false});}
function logEvent(message){
  state.events.unshift({time:timeNow(),message:message});state.events=state.events.slice(0,7);
  const box=$("activityList");if(box)box.innerHTML=renderEvents();
}
function renderEvents(){
  if(!state.events.length)return '<div class="empty"><div class="empty-code">NO SESSION EVENTS</div><p>导航、检索与设置操作会记录在这里。</p></div>';
  return state.events.map(function(e){return '<div class="event"><time>'+esc(e.time)+'</time><i></i><span>'+esc(e.message)+'</span></div>';}).join("");
}

function itemButton(item){
  return '<button class="nav-item" data-open="'+esc(item.id)+'" title="'+esc(item.id)+'"><span class="node"></span><span class="label">'+esc(item.t)+'</span><em class="role">'+esc(item.role||"")+'</em></button>';
}
function filteredGroup(group,kw){
  if(!kw)return group;
  return Object.assign({},group,{items:group.items.filter(function(it){return (it.t+" "+it.id+" "+it.role).toLowerCase().indexOf(kw)>=0;}),subs:(group.subs||[]).map(function(sub){return Object.assign({},sub,{items:sub.items.filter(function(it){return (it.t+" "+it.id+" "+it.role).toLowerCase().indexOf(kw)>=0;})});}).filter(function(sub){return sub.items.length;})});
}
function groupCount(group){return group.items.length+(group.subs||[]).reduce(function(n,s){return n+s.items.length;},0);}
function renderNav(raw){
  const kw=(raw||"").trim().toLowerCase();
  const groups=D.groups.map(function(g){return filteredGroup(g,kw);}).filter(function(g){return groupCount(g)>0;});
  nav.innerHTML=groups.map(function(group){
    const collapsed=!kw&&state.navCollapsed.has(group.id);
    let html='<section class="nav-group'+(collapsed?" collapsed":"")+'"><button class="nav-group-head" data-nav-group="'+esc(group.id)+'" aria-expanded="'+(!collapsed)+'"><span class="chev">▾</span>'+esc(group.code)+'<span class="count">'+groupCount(group)+'</span></button><div class="nav-items">';
    html+=group.items.map(itemButton).join("");
    (group.subs||[]).forEach(function(sub){html+='<div class="nav-line">'+esc(sub.name)+'</div>'+sub.items.map(itemButton).join("");});
    return html+'</div></section>';
  }).join("");
  markNav();
}
function markNav(){
  nav.querySelectorAll("[data-open]").forEach(function(b){b.classList.toggle("active",b.dataset.open===state.active);});
}
function updateCrumb(text){$("crumb").innerHTML="<b>KB://</b><span>"+esc(text)+"</span>";}
function closeMobileNav(){document.body.classList.remove("nav-open");}

function plainText(value){return String(value||"").replace(/<[^>]+>/g," ").replace(/&[a-zA-Z#0-9]+;/g," ").replace(/\s+/g," ").trim();}
function makeSummary(id,max){
  const page=D.page[id];if(!page)return"";
  let text=String(page.lead||"").replace(/\s+/g," ").trim();
  // 2026-11-06 修：这里原来回退到 page.raw，而该字段当天已从内嵌数据里删掉
  // （见 build_cyber.py 的说明）——回退永远取到空串，等于没有回退。改从 body 提取。
  if(!text){text=plainText(page.body||"");if(text.indexOf(page.t)===0)text=text.slice(page.t.length).trim();}
  return text.length>(max||150)?text.slice(0,max||150).trim()+"…":text;
}
function docBodyHtml(p){
  let body=p.body||"";
  const match=body.match(/<h1[^>]*>([\s\S]*?)<\/h1>/i);
  if(match&&plainText(match[1])===p.t)body=body.slice(0,match.index)+body.slice(match.index+match[0].length);
  return body;
}
function cssColor(name){return getComputedStyle(document.documentElement).getPropertyValue(name).trim()||colorMap.none;}
function statusColor(t){return cssColor(t==="none"?"--text3":"--"+t);}
function donutStyle(){
  let start=0;const parts=D.projStatus.map(function(s){
    const end=start+s.n/Math.max(1,D.projTotal)*100;
    const part=statusColor(s.t)+" "+start.toFixed(2)+"% "+end.toFixed(2)+"%";start=end;return part;
  });
  return "background:conic-gradient("+parts.join(",")+")";
}
function projectCard(p){
  const st=D.page[p.id].st;
  return '<article class="project-card" data-status="'+esc(st.l)+'"><div class="project-top"><span class="project-id">PROJECT NODE</span><span class="tag '+esc(st.t)+'">'+esc(st.l)+'</span></div><div class="project-title">'+esc(p.t)+'</div><div class="project-line">目标线 / '+esc(p.g)+'</div><div class="project-summary">'+esc(makeSummary(p.id,155))+'</div><div class="project-footer"><button class="btn" data-open="'+esc(p.id)+'">阅读完整档案 →</button></div></article>';
}
function groupSections(){
  function card(it){
    return '<button class="item-card" data-open="'+esc(it.id)+'"><span class="node">◇</span><span class="item-text"><span class="name">'+esc(it.t)+'</span><span class="excerpt">'+esc(makeSummary(it.id,92))+'</span></span><span class="role">'+esc(it.role||"")+'</span></button>';
  }
  return D.groups.map(function(group){
    let cards=group.items.map(card).join("");
    (group.subs||[]).forEach(function(sub){cards+='<div class="nav-line" style="grid-column:1/-1">'+esc(sub.name)+'</div>'+sub.items.map(card).join("");});
    return '<section class="group-section" id="sector-'+esc(group.id)+'"><button class="group-head" data-section="'+esc(group.id)+'" aria-expanded="true"><span class="group-code">'+esc(group.code)+'</span><span class="group-name">'+esc(group.name)+'</span><span class="group-count">'+groupCount(group)+' FILES</span><span class="group-arrow">▾</span></button><div class="item-list">'+cards+'</div></section>';
  }).join("");
}
function renderOverview(push){
  state.active="overview";
  if(push&&location.hash!=="#overview")history.pushState(null,"","#overview");
  updateCrumb("OVERVIEW / ALL SECTORS");
  const groupIds={PROJECTS:"projects",KNOWLEDGE:"knowledge",EXPERIENCE:"experience",SYSTEM:"system"};
  const stats=D.stats.map(function(s,i){
    const target=groupIds[s.l]||"projects";
    return '<button class="stat corner" data-stat="'+target+'"><div class="stat-top"><span>'+esc(s.l)+'</span><span class="stat-index">0'+(i+1)+'</span></div><strong class="stat-value" data-count="'+s.v+'">0</strong><div class="stat-label">'+esc(s.d)+'</div><div class="stat-line"><i data-width="'+Math.max(8,Math.round(s.v/D.total*100))+'"></i></div></button>';
  }).join("");
  const filters=['<button class="filter-btn active" data-filter="all">全部 '+D.projTotal+'</button>'].concat(D.projStatus.map(function(s){return '<button class="filter-btn" data-filter="'+esc(s.l)+'">'+esc(s.l)+' '+s.n+'</button>';})).join("");
  const legend=D.projStatus.map(function(s){return '<button data-filter="'+esc(s.l)+'"><i style="--c:'+statusColor(s.t)+'"></i><span>'+esc(s.l)+'</span><b>'+s.n+'</b></button>';}).join("");
  const recentPanel=(D.recent&&D.recent.length)?'<section class="panel corner"><div class="panel-head"><div class="panel-title"><span>06</span>RECENT EDITS</div><span class="panel-meta">近 '+D.recent.length+' 次</span></div><div class="recent">'+D.recent.map(function(r){return '<button class="recent-item" data-goto="'+esc(r.id)+'"><span class="rt">'+esc(r.t)+'</span><span class="rd">'+fmtDate(r.mt)+'</span></button>';}).join("")+'</div></section>':"";
  content.innerHTML='<div class="view"><div class="hero"><div><div class="eyebrow">KNOWLEDGE CORE / LIVE INDEX</div><h1>欢迎回到知识中枢</h1><p>真实索引 <b>'+D.total+'</b> 个 Markdown 页面。所有统计均来自当前知识库，会话事件仅记录你在此界面中的实际操作。</p></div><div class="hero-actions"><button class="btn" data-command="replay">重播开场</button><button class="btn primary" data-command="palette">命令面板 <span class="kbd">Ctrl K</span></button></div></div><div class="stats">'+stats+'</div><div class="overview-grid"><div class="overview-main"><section class="panel corner" id="projectMatrix"><div class="panel-head"><div class="panel-title"><span>01</span>PROJECT MATRIX</div><div class="filter-row">'+filters+'</div></div><div class="projects">'+D.projects.map(projectCard).join("")+'</div></section><section class="panel corner"><div class="panel-head"><div class="panel-title"><span>02</span>KNOWLEDGE SECTORS</div><span class="panel-meta">点击分区标题可展开 / 收起</span></div>'+groupSections()+'</section></div><aside class="rail"><section class="panel corner"><div class="panel-head"><div class="panel-title"><span>03</span>PROJECT STATUS</div></div><div class="status-chart"><div class="donut" style="'+donutStyle()+'"><div class="donut-center"><b>'+D.projTotal+'</b><span>PROJECTS</span></div></div><div class="legend">'+legend+'</div></div></section><section class="panel corner"><div class="panel-head"><div class="panel-title"><span>04</span>SESSION STREAM</div><span class="tag accent">LIVE</span></div><div class="activity" id="activityList">'+renderEvents()+'</div></section><section class="panel corner"><div class="panel-head"><div class="panel-title"><span>05</span>DATA SOURCE</div></div><div class="project-goal">BUILD / '+esc(D.built)+'</div><p style="margin-top:10px;color:var(--text2);font-size:11px">离线单文件 · 无外部依赖<br>动态数字、状态占比与事件流不使用模拟数据。</p></section>'+recentPanel+'</aside></div></div>';
  main.scrollTop=0;closeMobileNav();markNav();applyProjectFilter(state.status);animateStats();
  content.querySelectorAll("[data-goto]").forEach(function(el){el.onclick=function(){const gid=el.dataset.goto;history.pushState(null,"","#"+encodeURIComponent(gid));openPage(gid,false);};});
}
function animateStats(){
  content.querySelectorAll("[data-count]").forEach(function(el){
    const end=Number(el.dataset.count)||0;
    if(reduced){el.textContent=end;return;}
    const start=performance.now(),duration=650;
    function tick(now){const p=Math.min(1,(now-start)/duration);el.textContent=Math.round(end*(1-Math.pow(1-p,3)));if(p<1)requestAnimationFrame(tick);}
    requestAnimationFrame(tick);
  });
  requestAnimationFrame(function(){content.querySelectorAll("[data-width]").forEach(function(el){el.style.width=el.dataset.width+"%";});});
}
function applyProjectFilter(status){
  state.status=status||"all";
  content.querySelectorAll(".project-card").forEach(function(card){card.classList.toggle("hidden",state.status!=="all"&&card.dataset.status!==state.status);});
  content.querySelectorAll("[data-filter]").forEach(function(btn){btn.classList.toggle("active",btn.dataset.filter===state.status);});
}
function highlight(raw,kw){
  if(!kw)return esc(raw);const re=new RegExp(kw.replace(/[.*+?^${}()|[\]\\]/g,"\\$&"),"gi");
  let out="",last=0,match;
  while((match=re.exec(raw))&&match[0]){out+=esc(raw.slice(last,match.index))+"<mark>"+esc(match[0])+"</mark>";last=match.index+match[0].length;if(!re.global)break;}
  return out+esc(raw.slice(last));
}
function snippet(id,kw){
  // 从 SEARCH 里取已提取好的纯文本，不再读 page.raw（该字段 2026-11-06 已移除）
  const hit=SEARCH.find(function(x){return x.id===id;});
  const text=(hit&&hit.text)||"";
  // 2026-11-06 修（代码体检）：原来拿**原文**去 indexOf 小写的 needle。
  // 匹配本身是大小写无关的（showSearch 用 toLowerCase 比较），但定位这段却区分大小写：
  // 搜 "appid" 能找到含 "AppID" 的页，片段却永远从第 0 字开始，看不到命中处。
  const pos=text.toLowerCase().indexOf(kw.toLowerCase());
  const start=Math.max(0,(pos<0?0:pos)-65),raw=text.slice(start,start+220).replace(/\s+/g," ");
  return (start?"…":"")+highlight(raw,kw)+(start+220<text.length?"…":"");
}
function showSearch(raw){
  const kw=raw.trim();if(!kw){routeFromHash(false);return;}
  const needle=kw.toLowerCase();
  const hits=SEARCH.filter(function(p){return p.title.toLowerCase().indexOf(needle)>=0||p.path.toLowerCase().indexOf(needle)>=0||p.text.toLowerCase().indexOf(needle)>=0;});
  state.active="search";updateCrumb("SEARCH / "+kw);main.scrollTop=0;markNav();
  content.innerHTML='<div class="view"><div class="hero"><div><div class="eyebrow">FULL TEXT SCAN / LOCAL INDEX</div><h1>检索结果</h1><p>关键词「<b>'+esc(kw)+'</b>」命中 '+hits.length+' 个页面。按 Esc 清除检索并返回。</p></div></div><div class="search-results">'+(hits.length?hits.slice(0,80).map(function(p){return '<button class="result" data-open="'+esc(p.id)+'"><div class="result-head"><span class="tag accent">'+esc(p.g)+'</span><span class="result-path">'+esc(p.path)+'</span></div><div class="result-title">'+highlight(p.title,kw)+'</div><div class="result-snippet">'+snippet(p.id,kw)+'</div></button>';}).join("")+(hits.length>80?'<div class="empty">仅显示前 80 条，请缩小关键词范围。</div>':""):'<div class="empty corner"><div class="empty-code">NO MATCHING NODES</div><p>没有找到相关内容。尝试更短的关键词、项目名或状态。</p><button class="btn" data-command="clear-search" style="margin-top:16px">清除检索</button></div>')+'</div></div>';
}
function openPage(id,push){
  const p=D.page[id];if(!p){showError(id);return;}
  state.active=id;searchInput.value="";renderNav("");
  if(push&&location.hash!=="#"+id)history.pushState(null,"","#"+id);
  updateCrumb(p.g+" / "+p.t);
  content.innerHTML='<div class="view"><div class="hero"><div><div class="eyebrow">DOCUMENT NODE / '+esc(p.g)+'</div><h1>'+esc(p.t)+'</h1><p>'+esc(p.id)+'</p></div><div class="hero-actions"><button class="btn" data-command="overview">← 返回总览</button><button class="btn" data-command="palette">快速跳转</button></div></div><div class="doc-layout"><article class="article corner"><div class="doc-source">SOURCE / '+esc(p.id)+'</div><div class="doc-lead">'+esc(makeSummary(p.id,220))+'</div><div class="doc-body" id="docBody">'+docBodyHtml(p)+'</div></article><aside class="toc corner" id="toc"><div class="toc-title">ON THIS PAGE</div></aside></div></div>';
  buildToc();main.scrollTop=0;closeMobileNav();markNav();closePalette();logEvent("打开页面："+p.t);
}
function buildToc(){
  const headings=Array.from(content.querySelectorAll("#docBody h1,#docBody h2,#docBody h3,#docBody h4"));
  const toc=$("toc");if(!toc)return;
  if(!headings.length){toc.innerHTML='<div class="toc-title">ON THIS PAGE</div><div class="project-goal">本文档没有可导航标题</div>';return;}
  headings.forEach(function(h,i){h.id="heading-"+i;});
  toc.innerHTML='<div class="toc-title">ON THIS PAGE</div>'+headings.map(function(h,i){return '<button class="lvl'+h.tagName.slice(1)+'" data-heading="heading-'+i+'">'+esc(h.textContent)+'</button>';}).join("");
}
function showError(id){
  state.active="error";updateCrumb("ERROR / INVALID NODE");
  content.innerHTML='<div class="empty corner"><div class="empty-code">404 / NODE NOT FOUND</div><p>无法读取页面：'+esc(id)+'</p><button class="btn primary" data-command="overview" style="margin-top:18px">返回总览</button></div>';
}
function routeFromHash(push){
  // 2026-11-06 修（代码体检）：decodeURIComponent 遇到畸形百分号（#a%zz）会抛 URIError，
  // 而路由是在 hashchange 回调里跑的——异常一抛，页面就停在原地、像「点了没反应」。
  let id="";
  try{id=decodeURIComponent(location.hash.slice(1));}catch(e){id="";}
  if(!id||id==="overview")renderOverview(push);else openPage(id,push);
}
function scrollToSector(id){
  const target=$("sector-"+id)||$("projectMatrix");if(!target)return;
  target.classList.remove("collapsed");const head=target.querySelector(".group-head");if(head)head.setAttribute("aria-expanded","true");
  target.scrollIntoView({behavior:reduced?"auto":"smooth",block:"start"});logEvent("定位分区："+id.toUpperCase());
}

function openPalette(){
  previousFocus=document.activeElement;$("palette").classList.add("open");$("paletteInput").value="";state.paletteIndex=0;
  renderPalette("");setTimeout(function(){$("paletteInput").focus();},20);
}
function closePalette(){
  $("palette").classList.remove("open");if(previousFocus&&document.contains(previousFocus))previousFocus.focus();
}
function renderPalette(raw){
  const kw=raw.trim().toLowerCase();
  const commands=[
    {label:"返回工作台总览",hint:"NAVIGATION",command:"overview"},
    {label:"重播开场动画",hint:"APPEARANCE",command:"replay"},
    {label:"外观与开场设置",hint:"SYSTEM",command:"settings"},
    {label:"收起 / 展开导航",hint:"LAYOUT",command:"sidebar"}
  ];
  const pages=D.index.map(function(p){return{label:p.t,hint:p.g+" / PAGE",id:p.id};});
  state.paletteItems=commands.concat(pages).filter(function(item){return !kw||(item.label+" "+item.hint).toLowerCase().indexOf(kw)>=0;}).slice(0,40);
  state.paletteIndex=Math.max(0,Math.min(state.paletteIndex,state.paletteItems.length-1));
  $("paletteList").innerHTML=state.paletteItems.length?state.paletteItems.map(function(item,i){return '<button class="cmd-item'+(i===state.paletteIndex?" active":"")+'" data-palette-index="'+i+'"><span class="cmd-icon">'+(item.id?"◇":">")+'</span><span>'+esc(item.label)+'</span><small>'+esc(item.hint)+'</small></button>';}).join(""):'<div class="empty"><div class="empty-code">NO COMMAND FOUND</div><p>尝试页面名称或“设置”“总览”。</p></div>';
}
function executePalette(index){
  const item=state.paletteItems[index];if(!item)return;
  closePalette();if(item.id)openPage(item.id,true);else executeCommand(item.command);
}
function executeCommand(command){
  if(command==="overview")renderOverview(true);
  else if(command==="palette")openPalette();
  else if(command==="settings")openSettings();
  else if(command==="replay")startBoot();
  else if(command==="sidebar")toggleSidebar();
  else if(command==="clear-search"){searchInput.value="";renderNav("");renderOverview(true);searchInput.focus();}
}

/* ---------- 客户端链接状态：来自 check_links.detect() 的现场结果，构建时写进 KB_DATA ----
   build_cyber 现场调 detect()；_links_status.json 只是 --json 的调试快照，界面从不读它。
   档位与文案的唯一实现是 check_links.STATE_LABEL，页面只渲染 Python 送来的 t.label。 */
const LINK_MARK={ok:"●",warn:"▲",fail:"×",na:"—"};

function linkCard(t){
  const checks=(t.checks||[]).map(function(c){
    return '<div class="link-chk"><span class="mark '+c.s+'">'+(LINK_MARK[c.s]||"·")+'</span>'
      +'<span class="k">'+esc(c.k)+'</span><span class="n">'+esc(c.n)+'</span></div>';
  }).join("");
  return '<div class="link-card" data-state="'+t.state+'">'
    +'<div class="link-card-head"><span class="nm">'+esc(t.name)+'</span>'
    +'<span class="kd">'+esc(t.kind)+'</span>'
    +'<span class="st"><i></i>'+esc(t.label)+' '+t.passed+'/'+t.total+'</span></div>'
    +checks
    +'<p class="link-switch"><b>切换逻辑：</b>'+esc(t.switch)+'</p></div>';
}

function renderLinks(){
  const L=D.links,pill=$("linkPill");
  if(!pill)return;
  if(!L){
    pill.dataset.state="disabled";$("linkText").textContent="LINK 未检测";
    $("linkLegend").innerHTML="还没生成链接状态。跑一次 <b>kb.py all</b> 就会写入，赛博工作台直接读这份结果。";
    $("linksBody").innerHTML="";return;
  }
  pill.dataset.state=L.overall;
  $("linkText").textContent="LINK "+L.online+"/"+L.live;
  pill.title="客户端链接状态："+L.summary+"（点击查看）";
  $("linkLegend").innerHTML="<b>"+esc(L.overallLabel)+"</b> · "+esc(L.summary)
    +"<br>判据：规则加载 / 工作区根 / 写入通道 / 入口可达 —— 四个维度由同一份检测产出。检测时间 "+esc(L.built)+"。";
  $("linksBody").innerHTML=(L.tools||[]).map(linkCard).join("");
  $("linkRules").innerHTML='<h3>STATE MODEL / 四态与切换</h3><ol>'
    +'<li><b>未连接 → 已连接</b>：补齐该客户端的规则入口、工作区根、写入通道，再跑 <code>check_links.py</code> 确认各项全绿。</li>'
    +'<li><b>已连接 → 降级</b>：主体仍可用，但入口产物比 md 旧，或配置出现隐患（规则命令失效、MCP 配置错误等）。</li>'
    +'<li><b>降级 → 已连接</b>：跑 <code>kb.py all</code> 刷新工作台，并按提示清掉配置隐患。</li>'
    +'<li><b>任意 → 未连接</b>：规则文件或工作区根锚点丢失。</li>'
    +'<li><b>任意 → 停用</b>：在 <code>_tools/links_config.json</code> 的 <code>disabled</code> 数组里写客户端 id，界面上灰显，不再计入总数。</li>'
    +'</ol><p class="note">两个客户端的加载机制不同，所以「改完何时生效」也不同：WorkBuddy 要新开会话，Trae 要重开工作区。状态灯反映的是磁盘上的事实，不是会话里的记忆。</p>';
}

function openLinks(){
  previousFocus=document.activeElement;$("links").classList.add("open");
  setTimeout(function(){$("linksClose").focus();},80);
}
function closeLinks(){$("links").classList.remove("open");if(previousFocus&&document.contains(previousFocus))previousFocus.focus();}

/* ---------- 体检与联动状态 ----------
   数据来自 _tools/_lint_result.json，由 check_kb.py 每轮落盘。页面只读、不自己判。
   2026-11-06 三模块整合新增：整合前体检结论只写进 log.md，工作台上完全看不到
   「上次体检什么时候、有没有错」，三个模块里唯一不互通的就是这条数据。 */
function lintState(){
  const L=D.lint;
  if(!L)return "disabled";
  if(L.nErr)return "offline";
  if(L.nWarn||L.stale)return "degraded";
  return "linked";
}
function lintCard(title,code,state,ratio,rows){
  return '<div class="link-card" data-state="'+state+'">'
    +'<div class="link-card-head"><span class="nm">'+esc(title)+'</span>'
    +'<span class="kd">'+esc(code)+'</span>'
    +'<span class="st"><i></i>'+esc(ratio)+'</span></div>'+rows+'</div>';
}
function renderLint(){
  const L=D.lint,pill=$("lintPill");
  if(!pill)return;
  const st=lintState();
  pill.dataset.state=st;
  if(!L){
    $("lintText").textContent="LINT 未检测";
    pill.title="还没跑过体检（kb.py all）";
    $("lintLegend").innerHTML="还没跑过体检。跑 <b>kb.py all</b> 之后，这里会显示最近一次的结论与联动校验结果。";
    $("lintBody").innerHTML="";$("lintRules").innerHTML="";return;
  }
  const head=L.nErr?("LINT "+L.nErr+"E"):(L.nWarn?("LINT "+L.nWarn+"W"):"LINT OK");
  $("lintText").textContent=head;
  pill.title="体检 "+L.ranAt+"："+L.nErr+" error / "+L.nWarn+" warning"
    +(L.nInfo?(" / "+L.nInfo+" 提示"):"");
  $("lintLegend").innerHTML="<b>"+(L.nErr?"未通过":(L.nWarn?"通过（有提醒）":"全绿"))+"</b> · "
    +esc(L.ranAt)+" · 模式 "+esc(L.mode||"?")+" · 覆盖 "+L.pages+" 页"
    +(L.nInfo?(" · "+L.nInfo+" 条提示（不计入判绿）"):"")
    +(L.stale?"<br><b style=\"color:var(--warn)\">已过期：库内 md 比这次体检新，跑 kb.py all</b>":"")
    +"<br>结论由 <code>check_kb.py</code> 落盘，本页只读不判——界面与体检看的是同一份数据。"
    +"<br>三档口径：<b>error</b> 坏了 / <b>warning</b> 今天该动手 / <b>提示</b> 知道就行。"
    +"提示曾经也算 warning，于是灯天天是黄的——永远亮着的黄灯等于没有黄灯。";

  const LK=L.linkage||[];
  const okN=LK.filter(function(x){return x.ok;}).length;
  const lkRows=LK.length?LK.map(function(x){
    return '<div class="link-chk"><span class="mark '+(x.ok?"ok":"warn")+'">'+(x.ok?"●":"▲")+'</span>'
      +'<span class="k">'+esc(x.id)+'</span><span class="n">'+esc(x.name)+' — '+esc(x.detail)+'</span></div>';
  }).join(""):'<div class="link-chk"><span class="mark na">—</span><span class="k">—</span><span class="n">本轮没有产出联动结果</span></div>';

  // 2026-11-06：三档并列展示，但只有 error/warn 参与判色。提示用灰点，避免和"要动手"混在一起。
  const issues=(L.errors||[]).map(function(t){return {t:t,lv:"fail"};})
    .concat((L.warns||[]).map(function(t){return {t:t,lv:"warn"};}))
    .concat((L.infos||[]).map(function(t){return {t:t,lv:"na"};}));
  const issueRows=issues.length?issues.map(function(x){
    const mark=x.lv==="fail"?"×":(x.lv==="warn"?"▲":"·");
    const code=x.lv==="fail"?"ERR":(x.lv==="warn"?"WARN":"INFO");
    return '<div class="link-chk"><span class="mark '+x.lv+'">'+mark+'</span>'
      +'<span class="k">'+code+'</span><span class="n">'+esc(x.t)+'</span></div>';
  }).join(""):'<div class="link-chk"><span class="mark ok">●</span><span class="k">CLEAN</span><span class="n">本轮没有 error，也没有 warning</span></div>';

  $("lintBody").innerHTML=
    lintCard("联动点","LINKAGE",(okN===LK.length&&LK.length)?"linked":"degraded",okN+"/"+LK.length+" 通过",lkRows)
    +lintCard("问题清单","ISSUES",L.nErr?"offline":(L.nWarn?"degraded":"linked"),
              (L.nErr+L.nWarn)+" 条"+(L.nInfo?(" ＋ "+L.nInfo+" 提示"):""),issueRows);

  $("lintRules").innerHTML='<h3>LINKAGE RULES / 九项联动点</h3><ol>'
    +'<li><b>L1 目标线</b>：每个项目页的 <code>目标线：</code> 必须真实存在于 index.md 项目区，否则它在导航里会掉进「未分组」。</li>'
    +'<li><b>L2 空线</b>：index 每条线至少挂一个档案页。</li>'
    +'<li><b>L3 状态枚举</b>：AGENTS.md 的 <code>kb:status-enum</code> 锚点与 <code>kb_status.STATUS_ENUM</code> 逐项一致。</li>'
    +'<li><b>L4 经验阈值</b>：AGENTS.md 的 <code>kb:exp-threshold</code> 锚点与 check_kb 的三个常量一致。</li>'
    +'<li><b>L5 页数</b>：工作台内嵌的页数等于库里实际的页数。</li>'
    +'<li><b>L6 结论可读</b>：<code>_lint_result.json</code> 存在且结构有效。「这份结论有没有过期」不在这一项判，看本面板顶部的过期提示与 <code>kb.py status</code>——一项每轮必然报的检查，只会训练人忽略 warning。</li>'
    +'<li><b>L7 入口唯一</b>：规则层只出现 <code>kb.py all</code>，不再并列两条 python 命令。</li>'
    +'<li><b>L8 文案残留</b>：界面里不再提已经下线的产物。</li>'
    +'<li><b>L9 query 归档</b>：最近 14 天内至少有一条 <code>query</code> 记录。这条是给「好答案必须归档」配的判据——那条规则写了很久、<code>log.md</code> 里 query 一直是 0 条，因为没有检查在盯。</li>'
    +'</ol><p class="note">这九项就是「改一个模块，另两个必须跟上」的可执行版本。规则写在 <code>wiki/knowledge/三模块整合体系.md</code>，判据实现在 <code>check_kb.check_linkage()</code>——只写在文档里、没有机器判据的约定，等于没写。</p>';
}
function openLint(){
  previousFocus=document.activeElement;$("lint").classList.add("open");
  setTimeout(function(){$("lintClose").focus();},80);
}
function closeLint(){$("lint").classList.remove("open");if(previousFocus&&document.contains(previousFocus))previousFocus.focus();}

function openSettings(){
  previousFocus=document.activeElement;fillConfig();$("settings").classList.add("open");
  setTimeout(function(){$("configLogo").focus();},80);
}
function closeSettings(){$("settings").classList.remove("open");if(previousFocus&&document.contains(previousFocus))previousFocus.focus();}
function saveConfig(replay){
  settings=readConfig();persistSettings();applySettings();closeSettings();logEvent("更新外观与开场配置");toast("设置已保存到本机");
  if(replay)setTimeout(function(){startBoot(true);},100);
}
function toggleSidebar(){
  if(window.matchMedia("(max-width:840px)").matches)document.body.classList.toggle("nav-open");
  else document.body.classList.toggle("side-fold");
}

function startBoot(force){
  // 只播首次：浅色工作台下线后，赛博版要承担"快速查一页"的场景，不能每次拦一个开场
  if(!force&&safeGet("kb.booted.v1")==="1"){$("boot").hidden=true;return;}
  safeSet("kb.booted.v1","1");
  closePalette();$("settings").classList.remove("open");cancelAnimationFrame(bootFrame);clearTimeout(bootHideTimer);clearTimeout(mediaTimer);
  const video=$("bootVideo");video.pause();video.onended=null;
  const boot=$("boot");boot.hidden=false;boot.classList.remove("leaving");state.bootActive=true;bootMode=bootMedia.url?"media":"terminal";
  if(bootMedia.url)startMediaBoot();else startTerminalBoot();
}
function startMediaBoot(){
  const stage=$("bootMediaStage"),image=$("bootImage"),video=$("bootVideo");
  stage.hidden=false;$("bootCore").hidden=true;image.hidden=true;video.hidden=true;
  if(bootMedia.type.indexOf("video/")===0){
    if(reduced){finishBoot();return;}
    video.hidden=false;video.src=bootMedia.url;video.currentTime=0;
    video.onended=finishBoot;
    video.onerror=function(){if(state.bootActive){toast("视频无法解码，已回退终端开场");startTerminalBoot();}};
    const promise=video.play();if(promise&&promise.catch)promise.catch(function(){if(state.bootActive){toast("视频自动播放失败，已回退终端开场");startTerminalBoot();}});
  }else{
    image.hidden=false;image.src=bootMedia.url;
    image.onerror=function(){if(state.bootActive){toast("图片无法读取，已回退终端开场");startTerminalBoot();}};
  }
  mediaTimer=setTimeout(finishBoot,reduced?250:settings.mediaDuration);
}
function startTerminalBoot(){
  clearTimeout(mediaTimer);const video=$("bootVideo");video.pause();video.onended=null;
  $("bootMediaStage").hidden=true;$("bootCore").hidden=false;state.bootActive=true;bootMode="terminal";
  $("bootTerminal").innerHTML=settings.lines.map(function(line){return '<div class="boot-line">'+esc(line)+'</div>';}).join("");
  $("bootBar").style.width="0%";$("bootPercent").textContent="000%";
  const duration=reduced?250:settings.duration,start=performance.now();
  function tick(now){
    if(!state.bootActive)return;
    const progress=Math.min(1,(now-start)/duration),percent=Math.round(progress*100);
    $("bootBar").style.width=percent+"%";$("bootPercent").textContent=String(percent).padStart(3,"0")+"%";
    const visible=Math.min(settings.lines.length,Math.floor(progress*(settings.lines.length+1)));
    $("bootTerminal").querySelectorAll(".boot-line").forEach(function(line,i){line.classList.toggle("visible",i<visible);});
    if(progress<1)bootFrame=requestAnimationFrame(tick);else finishBoot();
  }
  bootFrame=requestAnimationFrame(tick);
}
function finishBoot(){
  if(!state.bootActive)return;state.bootActive=false;cancelAnimationFrame(bootFrame);clearTimeout(mediaTimer);
  const video=$("bootVideo");video.pause();video.onended=null;$("bootMediaStage").hidden=true;$("bootCore").hidden=false;
  $("bootBar").style.width="100%";$("bootPercent").textContent="100%";$("boot").classList.add("leaving");
  bootHideTimer=setTimeout(function(){$("boot").hidden=true;$("boot").classList.remove("leaving");},reduced?0:290);
  logEvent(bootMode==="media"?"全屏媒体开场结束，进入工作台":"终端自检开场结束，进入工作台");
}

nav.addEventListener("click",function(e){
  const group=e.target.closest("[data-nav-group]");if(group){const id=group.dataset.navGroup;if(state.navCollapsed.has(id))state.navCollapsed.delete(id);else state.navCollapsed.add(id);renderNav(searchInput.value);return;}
  const open=e.target.closest("[data-open]");if(open)openPage(open.dataset.open,true);
});
content.addEventListener("click",function(e){
  const open=e.target.closest("[data-open]");if(open){openPage(open.dataset.open,true);return;}
  const command=e.target.closest("[data-command]");if(command){executeCommand(command.dataset.command);return;}
  const filter=e.target.closest("[data-filter]");if(filter){applyProjectFilter(filter.dataset.filter);logEvent("筛选项目状态："+filter.dataset.filter);return;}
  const stat=e.target.closest("[data-stat]");if(stat){scrollToSector(stat.dataset.stat);return;}
  const section=e.target.closest("[data-section]");if(section){const box=$("sector-"+section.dataset.section);box.classList.toggle("collapsed");section.setAttribute("aria-expanded",String(!box.classList.contains("collapsed")));return;}
  const heading=e.target.closest("[data-heading]");if(heading){const el=$(heading.dataset.heading);if(el){const top=el.getBoundingClientRect().top-main.getBoundingClientRect().top+main.scrollTop-18;main.scrollTo({top:top,behavior:reduced?"auto":"smooth"});}return;}
});
searchInput.addEventListener("input",function(){
  clearTimeout(searchTimer);renderNav(searchInput.value);
  searchTimer=setTimeout(function(){showSearch(searchInput.value);},140);
});
searchInput.addEventListener("keydown",function(e){
  if(e.key==="Escape"){e.preventDefault();searchInput.value="";renderNav("");routeFromHash(false);searchInput.blur();}
  else if(e.key==="ArrowDown"){e.preventDefault();const first=nav.querySelector(".nav-item");if(first)first.focus();}
  else if(e.key==="Enter"&&searchInput.value.trim()){e.preventDefault();const needle=searchInput.value.trim().toLowerCase();const hit=SEARCH.find(function(p){return p.title.toLowerCase().indexOf(needle)>=0||p.path.toLowerCase().indexOf(needle)>=0||p.text.toLowerCase().indexOf(needle)>=0;});if(hit)openPage(hit.id,true);else toast("没有匹配页面");}
});
nav.addEventListener("keydown",function(e){
  if(!["ArrowDown","ArrowUp","Home","End"].includes(e.key))return;
  const items=Array.from(nav.querySelectorAll(".nav-item"));if(!items.length)return;e.preventDefault();
  let index=items.indexOf(document.activeElement);
  if(e.key==="Home")index=0;else if(e.key==="End")index=items.length-1;else index=e.key==="ArrowDown"?Math.min(items.length-1,index+1):Math.max(0,index-1);
  items[index].focus();
});
$("paletteInput").addEventListener("input",function(){state.paletteIndex=0;renderPalette(this.value);});
$("paletteInput").addEventListener("keydown",function(e){
  if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();const delta=e.key==="ArrowDown"?1:-1;state.paletteIndex=(state.paletteIndex+delta+state.paletteItems.length)%state.paletteItems.length;renderPalette(this.value);const active=$("paletteList").querySelector(".active");if(active)active.scrollIntoView({block:"nearest"});}
  else if(e.key==="Enter"){e.preventDefault();executePalette(state.paletteIndex);}
});
$("paletteList").addEventListener("click",function(e){const item=e.target.closest("[data-palette-index]");if(item)executePalette(Number(item.dataset.paletteIndex));});
$("palette").addEventListener("click",function(e){if(e.target===$("palette"))closePalette();});
$("commandBtn").addEventListener("click",openPalette);$("settingsBtn").addEventListener("click",openSettings);
$("settingsClose").addEventListener("click",closeSettings);$("settingsScrim").addEventListener("click",closeSettings);
$("linkPill").addEventListener("click",openLinks);$("linksClose").addEventListener("click",closeLinks);$("linksScrim").addEventListener("click",closeLinks);
$("lintPill").addEventListener("click",openLint);$("lintClose").addEventListener("click",closeLint);$("lintScrim").addEventListener("click",closeLint);
$("replayBtn").addEventListener("click",function(){startBoot(true);});$("sideBtn").addEventListener("click",toggleSidebar);$("sideScrim").addEventListener("click",closeMobileNav);
$("brand").addEventListener("click",function(){renderOverview(true);});$("brand").addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();renderOverview(true);}});
$("themeOptions").addEventListener("click",function(e){const choice=e.target.closest("[data-theme-choice]");if(!choice)return;document.querySelectorAll("[data-theme-choice]").forEach(function(b){b.classList.toggle("active",b===choice);});});
$("configDuration").addEventListener("input",function(){$("durationValue").textContent=(Number(this.value)/1000).toFixed(1)+" s";});
$("configMediaDuration").addEventListener("input",function(){$("mediaDurationValue").textContent=(Number(this.value)/1000).toFixed(1)+" s";});
$("configMedia").addEventListener("change",function(){if(this.files&&this.files[0])saveBootMedia(this.files[0]);});
$("clearMedia").addEventListener("click",clearBootMedia);
$("saveSettings").addEventListener("click",function(){saveConfig(true);});$("applySettings").addEventListener("click",function(){saveConfig(false);});
$("resetSettings").addEventListener("click",function(){settings=Object.assign({},DEFAULTS,{lines:DEFAULTS.lines.slice()});persistSettings();applySettings();fillConfig();toast("已恢复默认外观与开场");logEvent("恢复默认开场配置");});
$("boot").addEventListener("click",finishBoot);$("bootSkip").addEventListener("click",function(e){e.stopPropagation();finishBoot();});
$("mediaNext").addEventListener("click",function(e){e.stopPropagation();finishBoot();});

document.addEventListener("keydown",function(e){
  if(state.bootActive&&["Escape","Enter"," "].includes(e.key)){e.preventDefault();e.stopPropagation();finishBoot();return;}
  const tag=(e.target.tagName||"").toLowerCase(),typing=tag==="input"||tag==="textarea"||tag==="select";
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"){e.preventDefault();openPalette();return;}
  if(e.key==="Escape"){
    if($("palette").classList.contains("open")){closePalette();return;}
    if($("settings").classList.contains("open")){closeSettings();return;}
    if($("links").classList.contains("open")){closeLinks();return;}
    if($("lint").classList.contains("open")){closeLint();return;}
    if(document.body.classList.contains("nav-open")){closeMobileNav();return;}
  }
  if(!typing&&e.key==="/"){e.preventDefault();searchInput.focus();searchInput.select();}
  if(!typing&&e.key.toLowerCase()==="b"){e.preventDefault();toggleSidebar();}
  if(e.key==="Tab"){
    const container=$("settings").classList.contains("open")?$("settings"):$("links").classList.contains("open")?$("links"):$("lint").classList.contains("open")?$("lint"):$("palette").classList.contains("open")?$("palette"):null;
    if(container)trapFocus(container,e);
  }
});
function trapFocus(container,e){
  const nodes=Array.from(container.querySelectorAll('button:not([disabled]),input:not([disabled]),textarea:not([disabled]),select:not([disabled]),[tabindex="0"]')).filter(function(el){return el.offsetParent!==null;});
  if(!nodes.length)return;const first=nodes[0],last=nodes[nodes.length-1];
  if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
  else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
}
main.addEventListener("scroll",function(){
  const max=main.scrollHeight-main.clientHeight;$("readProgress").style.width=(max>0?Math.min(100,main.scrollTop/max*100):0)+"%";
  const toc=$("toc");if(!toc)return;const headings=Array.from(content.querySelectorAll("#docBody h1,#docBody h2,#docBody h3,#docBody h4"));let current=headings[0];
  headings.forEach(function(h){if(h.getBoundingClientRect().top<=main.getBoundingClientRect().top+145)current=h;});
  toc.querySelectorAll("[data-heading]").forEach(function(b){b.classList.toggle("active",current&&b.dataset.heading===current.id);});
},{passive:true});
let _ptr=null,_ptrRaf=0;
document.addEventListener("pointermove",function(e){
  // 2026-11-06：原来每一次 pointermove 都直接写样式 + 读 getBoundingClientRect（强制同步布局）。
  // 指针设备一秒能发 120+ 次事件，悬停在卡片上时等于每帧打断一次布局。
  // 现在只记录最后一次位置，用 requestAnimationFrame 合并成一帧一次。
  _ptr={x:e.clientX,y:e.clientY,el:e.target};
  if(_ptrRaf)return;
  _ptrRaf=requestAnimationFrame(function(){
    _ptrRaf=0;const p=_ptr;if(!p)return;
    const amb=$("ambient");if(amb){amb.style.left=p.x+"px";amb.style.top=p.y+"px";}
    const stat=p.el&&p.el.closest?p.el.closest(".stat"):null;
    if(stat){const r=stat.getBoundingClientRect();stat.style.setProperty("--mx",(p.x-r.left)+"px");stat.style.setProperty("--my",(p.y-r.top)+"px");}
  });
},{passive:true});
window.addEventListener("popstate",function(){searchInput.value="";renderNav("");routeFromHash(false);});
// 2026-11-06 链接修复：正文里的 <a href="#页面id"> 靠浏览器改 hash 导航，
// 只监听 popstate 抓不到（hash 变化只发 hashchange）。缺这一条时点内链
// 地址栏变了、内容停在原页，看起来就是「链接点了没反应」。
window.addEventListener("hashchange",function(){searchInput.value="";renderNav("");routeFromHash(false);});
window.addEventListener("resize",function(){if(window.innerWidth>840)document.body.classList.remove("nav-open");});

try{applySettings();renderLinks();renderLint();renderNav("");routeFromHash(false);}
catch(e){fatalBanner(e&&e.message?e.message:String(e));}
state.events.unshift({time:timeNow(),message:"已载入 "+D.total+" 个真实 Markdown 页面"});
const activity=$("activityList");if(activity)activity.innerHTML=renderEvents();
setInterval(function(){$("clock").textContent=timeNow();},1000);$("clock").textContent=timeNow();
loadBootMedia().then(startBoot).catch(startBoot);
})();
