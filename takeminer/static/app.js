'use strict';
const $ = id => document.getElementById(id);
const paths = {
  download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
  play:'<path d="M6 4v16l14-8z" fill="currentColor"/>', pause:'<path d="M8 5v14m8-14v14" stroke-width="4"/>',
  film:'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18M17 3v18M3 9h4m10 0h4M3 15h4m10 0h4"/>',
  monitor:'<rect x="2" y="4" width="20" height="14" rx="2"/><path d="m10 8 5 3-5 3zm-2 13h8"/>',
  layers:'<path d="m2 7 10-5 10 5-10 5zm0 5 10 5 10-5M2 17l10 5 10-5"/>',
  plus:'<path d="M12 4v16M4 12h16"/>', close:'<path d="M6 6l12 12M6 18 18 6"/>',
  shield:'<path d="M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 12l3 3 5-6"/>',
  shuffle:'<path d="M3 5h3c5 0 7 14 12 14h3m-3-3 3 3-3 3M3 19h3q2 0 4-4m4-6q2-4 4-4h3m-3-3 3 3-3 3"/>',
  timeline:'<path d="M3 5h18M3 11h6m4 0h8M3 17h12m4 0h2M11 3v10m6 2v6"/>',
  sliders:'<path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
  expand:'<path d="M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5"/>',
  mute:'<path d="M3 9h4l5-4v14l-5-4H3zm13 1 5 5m0-5-5 5"/>',
  sound:'<path d="M3 9h4l5-4v14l-5-4H3zm13-1q4 4 0 8m3-11q6 7 0 14"/>',
  lock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
  ban:'<circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/>',
  undo:'<path d="M3 10h12a6 6 0 0 1 0 12h-4M3 10l5-5m-5 5 5 5"/>',
  down:'<path d="m6 9 6 6 6-6"/>',check:'<path d="m5 12 5 5L20 6"/>',
  arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
  link:'<path d="m10 14 4-4M9 10l-3 3a4 4 0 1 0 5 6l3-3m-4-8 3-3a4 4 0 0 1 6 6l-3 3"/>',
  upload:'<path d="M12 16V3m-5 5 5-5 5 5M3 15v5h18v-5"/>',
  refresh:'<path d="M4 11a8 8 0 0 1 14-4l2 2m0-5v5h-5m5 4a8 8 0 0 1-14 4l-2-2m0 5v-5h5"/>'
};
const icon = name => '<svg viewBox="0 0 24 24" aria-hidden="true">'+paths[name]+'</svg>';
document.querySelectorAll('[data-icon]').forEach(el => el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)));
const esc = s => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => Number(n.toFixed(3)).toString();
const period = r => fmt(r.start)+'–'+fmt(r.end);
const letter = i => 'ABC'[i];
const colors = ['#ff9b60','#83bcff','#c6a2ff','#64d9c2','#f1cd77'];
const color = id => colors[(Number(id.slice(1))-1)%colors.length];
const states = {usable:'可用',review:'勉强',broken:'崩坏'};
const kinds = {multi_take:'多条拼接',single_take:'单条连续',single_take_cuts:'单条跳剪'};
let pid, report, plans, demo, chosen=0, marked={}, selection, anchor, busy=false, dirty=false;
let master, shot='', quoteVersion=0;
const expanded = new Set();
const video = $('video');
const cursor = document.createElement('span');
cursor.className='playhead';
cursor.setAttribute('aria-hidden','true');
const endpoint = name => '/api/projects/'+pid+'/'+name;
const takeFor = id => report.takes.find(t => t.id===id);
const key = (id,i) => id+':'+i;

function error(message='') {
  $('error').textContent=message;
  $('error').hidden=!message;
  if(message) $('error').scrollIntoView({block:'nearest'});
}
function stage(text) { $('stage').textContent=text; }
async function action(work) {
  if(busy) return;
  busy=true;
  $('tip').hidden=true;
  $('workspace').inert=true;
  document.querySelector('header').inert=true;
  $('busy').hidden=false;
  error();
  try { await work(); }
  catch(e) { error(e.message||'处理失败，请重试'); }
  finally {
    busy=false;
    $('busy').hidden=true;
    $('workspace').inert=false;
    document.querySelector('header').inert=false;
  }
}
async function api(url, data={}, binary=false, method="POST") {
  const file = data instanceof File;
  let res;
  try {
    res = await fetch(url,file ? {method:'PUT',body:data} :
      {method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  } catch { throw Error('无法连接本地工作台，请检查服务是否运行。'); }
  if(binary && res.ok) return res.blob();
  const result = await res.json().catch(()=>({}));
  if(!res.ok) {
    const err = Error(typeof result.detail==='string' ? result.detail : '本地处理失败，请检查素材和参数后重试。');
    err.status=res.status;
    throw err;
  }
  return result;
}
function remember() {
  if(!report) return;
  try {
    localStorage.setItem('tm-workspace', JSON.stringify({pid,demo,shot,params:report.params,marked,
      weighted:$('refWeight').checked,target:Number($('target').value)||6,chosen}));
  } catch { /* 隐私模式下仍可使用当前页面 */ }
}
async function importGroup(files) {
  if(files && (!files.length || files.length>12 || files.some(f=>!/[.](mov|webm|mp4)$/i.test(f.name) || f.size>256*1024**2)
    || files.reduce((s,f)=>s+f.size,0)>1024**3)) {
    throw Error('请选择 1–12 个 MP4、MOV 或 WebM，单个最大 256 MiB，合计不超过 1 GiB。');
  }
  stage(files?'创建本地项目…':'准备海边缆车演示…');
  const next=(await api(files?'/api/projects':'/api/demo')).id;
  if(files) {
    for(const [i,f] of files.entries()) {
      stage('本地导入 '+(i+1)+' / '+files.length+' · '+f.name);
      await api('/api/projects/'+next+'/takes?name='+encodeURIComponent(f.name),f);
    }
  }
  await loadGroup({pid:next,demo:!files,target:6,params:{step:.5,usable_score:70}});
}
async function loadGroup(saved) {
  stage('逐片分析画面和音频，提取缩略图…');
  const data = await api('/api/projects/'+saved.pid+'/analyze', saved.params);
  pid=saved.pid; demo=saved.demo; master=data; marked=saved.marked||{};
  $('refWeight').checked=!!data.reference && !!saved.weighted;
  $('refImport').disabled=$('srtImport').disabled=$('boardImport').disabled=false;
  await showGroup(saved.shot||'',saved.target,saved.chosen||0);
}
async function showGroup(id,target,index=0) {
  const b=master.board;
  const item=b?.shots.find(s=>s.id===id);
  const takes=item?master.takes.filter(t=>b.groups[t.id]===id):master.takes;
  if(!takes.length) throw Error('此分镜还没有素材，请展开手动归组。');
  shot=item?id:'';
  report={...master,takes};
  drawBoard();
  drawReference();
  $('delivery').hidden=true;
  quoteVersion++;
  $('project').textContent=demo?'海边缆车 · 演示项目':'本地拼镜项目';
  $('target').value=target??item?.target??6;
  $('settings').disabled=$('generate').disabled=false;
  expanded.clear();
  resetPlayer('正在生成拼镜方案…');
  plans=null;
  $('plans').innerHTML='<div class="empty">正在比较候选片段…</div>';
  $('planWarnings').hidden=true;
  selection=null;
  renderTracks();
  const t=report.takes[0];
  const i=Math.max(0,t.timeline.findIndex(r=>r.state==='usable'));
  select(t.id,i,i);
  remember();
  await assemblePlans(index);
}
function rules(type) {
  const result=[];
  for(const t of report.takes) {
    t.timeline.forEach((r,i)=>{
      if(marked[key(t.id,i)]!==type) return;
      const prev=result.at(-1);
      if(prev && prev[0]===t.id && prev[2]===r.start) prev[2]=r.end;
      else result.push([t.id,r.start,r.end]);
    });
  }
  return result;
}
function needPlans() {
  dirty=true;
  $('delivery').hidden=true;
  quoteVersion++;
  if(!plans) return;
  $('planWarnings').hidden=false;
  $('planWarnings').textContent='参数或区间已改变。点击「生成方案」更新上次结果。';
  document.querySelectorAll('.card').forEach(c=>c.disabled=true);
  $('current').textContent='上次方案 '+letter(chosen);
}
async function assemblePlans(index=0) {
  stage('比较质量、时长和切点连续性…');
  const options={analysis_id:report.analysis_id,shot,target:Number($('target').value),
    reference_weight:report.reference && $('refWeight').checked ? .35 : 0,
    locks:rules('lock'),excludes:rules('exclude')};
  plans=await api(endpoint('assemble'),options);
  dirty=false;
  $('planWarnings').textContent=plans.warnings.join('。');
  $('planWarnings').hidden=!plans.warnings.length;
  await preview(Math.min(index,plans.candidates.length-1));
}
function renderPlans() {
  $('plans').innerHTML=plans.candidates.map((p,i)=>{
    const count=p.clips.length, cost=p.continuity_cost;
    const desc=count===1?'连续取用，无转场损失':
      ((cost/(count-1)<1?'衔接自然':cost/(count-1)<3?'衔接较平稳':'切点差异明显')+' · 连续性扣 '+cost.toFixed(2)+' 分');
    const route=p.clips.map(c=>'<span class="src" style="--source:'+color(c.take)+'"><b>'+c.take+'</b>'+period(c)+'s</span>').join(icon('arrow'));
    return '<button class="card '+(i===chosen?'active':'')+'" aria-pressed="'+(i===chosen)+'" data-plan="'+i+'">'+
      '<span class="cardhead"><span class="radio">'+(i===chosen?icon('check'):'')+'</span><strong>方案 '+letter(i)+'</strong>'+
      (i===0?'<span class="badge best">推荐</span>':'')+'<span class="badge">'+kinds[p.kind]+'</span>'+
      '<span class="nums">'+fmt(p.duration)+' 秒 · '+count+' 段</span><span class="score">'+p.score.toFixed(2)+'<small>分</small></span></span>'+
      '<span class="route">'+route+'</span><span class="continuity">'+icon('link')+desc+
      (p.reference_score!=null?' · 质量 '+p.quality.toFixed(1)+' · 匹配 '+p.reference_score.toFixed(1):'')+
      (p.shortfall?' · 还差 '+fmt(p.shortfall)+' 秒':'')+'</span></button>';
  }).join('');
}
function renderReshoots() {
  const items=plans.reshoot_suggestions;
  $('reshootTitle').textContent='补拍建议 · 启发式判断 '+(items.length?'（'+items.length+'）':' · 暂无缺口');
  $('reshootList').innerHTML=items.map((item,i)=>{
    const affected=item.affected_candidates.map(n=>letter(n-1)).join('、');
    const use=affected?'涉及方案 '+affected:'当前候选已避开';
    return '<div class="reshootRow"><div><strong class="'+(item.priority==='高'?'brokenText':'reviewText')+'">'+
      item.priority+'优先级 · 补拍 '+item.suggested_seconds+' 秒</strong>　'+use+
      '<p>'+esc(item.prompt)+'</p></div><button data-copy="'+i+'">复制提示词</button></div>';
  }).join('');
}
$('reshootList').onclick=async e=>{
  const button=e.target.closest('button[data-copy]');
  if(!button) return;
  const text=plans.reshoot_suggestions[Number(button.dataset.copy)].prompt;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent='已复制';
  } catch {
    const selection=window.getSelection();
    selection.selectAllChildren(button.parentElement.querySelector('p'));
    button.textContent='已选中，请手动复制';
  }
  setTimeout(()=>button.textContent='复制提示词',2200);
};
async function refreshReshoots() {
  if(!plans || dirty) return;
  $('reshootList').replaceChildren();
  $('reshootTitle').textContent='正在更新补拍建议…';
  plans=await api(endpoint('assemble'),plans.rules);
  renderReshoots();
}
function resetPlayer(message) {
  cursor.remove();
  video.pause();
  video.removeAttribute('src');
  video.load();
  $('centerPlay').hidden=true;
  $('placeholder').hidden=false;
  $('placeholder').textContent=message;
  $('format').textContent='';
  $('current').textContent='';
  ['play','sound','full','seek'].forEach(id=>$(id).disabled=true);
  sync();
}
async function preview(index) {
  chosen=index;
  remember();
  renderPlans();
  renderReshoots();
  $('delivery').hidden=false;
  $('exportLabel').textContent='方案 '+letter(index);
  updateCost();
  stage('FFmpeg 正在本地渲染方案 '+letter(index)+'…');
  resetPlayer('正在准备预览…');
  $('current').textContent='方案 '+letter(index);
  try {
    const result=await api(endpoint('preview'),{plan_id:plans.plan_id,index});
    video.src=result.url;
    video.load();
  } catch(e) {
    $('placeholder').textContent='渲染失败。点击方案可重试。';
    throw e;
  }
}

function clock(value) {
  const t=Math.floor((value||0)*10);
  return String(Math.floor(t/600)).padStart(2,'0')+':'+String(Math.floor(t/10)%60).padStart(2,'0')+'.'+t%10;
}
// 将预览播放位置换算回该段源片时间。标记仅供定位，实际切点仍以候选 JSON 为准。
function showSource() {
  cursor.remove();
  if(!plans || !video.hasAttribute('src') || video.readyState<2) return;
  let time=video.currentTime;
  const clips=plans.candidates[chosen].clips;
  for(const clip of clips) {
    const length=clip.end-clip.start;
    if(time<length || clip===clips.at(-1)) {
      const row=document.querySelector('.cells[data-track="'+clip.take+'"]');
      const max=Math.max(...report.takes.map(t=>t.metadata.duration));
      cursor.style.left=(100*Math.min(clip.end,clip.start+time)/max)+'%';
      row.append(cursor);
      break;
    }
    time-=length;
  }
}
function sync() {
  showSource();
  const pct=video.duration?video.currentTime/video.duration:0;
  $('seek').value=pct;
  $('seek').style.setProperty('--progress',pct*100+'%');
  $('elapsed').textContent=clock(video.currentTime);
  $('duration').textContent=clock(video.duration);
  $('play').innerHTML=icon(video.paused?'play':'pause');
  $('play').setAttribute('aria-label',video.paused?'播放':'暂停');
  $('centerPlay').hidden=!video.paused||video.readyState<2||!video.hasAttribute('src');
}
video.onloadeddata=()=>{
  $('placeholder').hidden=true;
  $('format').textContent=video.videoWidth+' × '+video.videoHeight+' · MP4';
  ['play','sound','full','seek'].forEach(id=>$(id).disabled=false);
  sync();
};
video.onerror=()=>{
  if(!video.hasAttribute('src')) return;
  resetPlayer('预览无法播放，请重试或使用支持 H.264 的浏览器。');
  error('浏览器无法读取预览 MP4，请重新选择方案。');
};
video.ontimeupdate=video.onplay=video.onpause=video.onended=sync;
video.volume=.2;
video.muted=true;
$('play').onclick=$('centerPlay').onclick=video.onclick=()=>{
  if(video.readyState<2) return;
  if(video.paused) video.play().catch(()=>error('播放受阻，请检查浏览器的媒体播放权限。'));
  else video.pause();
};
$('seek').oninput=()=>{video.currentTime=Number($('seek').value)*video.duration;};
$('sound').onclick=()=>{
  video.muted=!video.muted;
  $('sound').innerHTML=icon(video.muted?'mute':'sound');
  $('sound').setAttribute('aria-label',video.muted?'取消静音':'静音');
};
$('full').onclick=async()=>{
  try {
    if(document.fullscreenElement) await document.exitFullscreen();
    else if($('player').requestFullscreen) await $('player').requestFullscreen();
    else video.webkitEnterFullscreen();
  } catch {error('当前浏览器不支持全屏播放。');}
};

// 索引按源 take 和时间片建立，同一片可以同时覆盖多条字幕。
const cueIndex=new Map();
function cueStats(hit) {
  if(!hit.overlap_seconds) return '未覆盖已评分画面';
  const ratios=Object.entries(states).map(([k,label])=>label+' '+Number((hit.ratios[k]*100).toFixed(1))+'%');
  return '覆盖 '+hit.overlap_seconds+' 秒 · '+ratios.join(' / ')+
    (hit.uncovered_seconds?' · 未覆盖 '+hit.uncovered_seconds+' 秒':'')+
    (hit.needs_reshoot?' · 建议补拍或换 take':'');
}
function drawSubtitles() {
  cueIndex.clear();
  const data=report.subtitles;
  $('subtitlePanel').hidden=!data;
  $('cueList').replaceChildren();
  if(!data) return;
  let flagged=0;
  const rows=data.entries.map(cue=>{
    const hits=report.takes.map(t=>{
      const hit=cue.takes[t.id];
      if(!hit) return '';
      const segments=hit.segments;
      for(const segment of segments) {
        const k=key(t.id,segment.index);
        if(!cueIndex.has(k)) cueIndex.set(k,[]);
        cueIndex.get(k).push({cue,hit,segment});
      }
      if(hit.needs_reshoot) flagged++;
      const range=segments.length?'data-range="'+t.id+'" data-a="'+segments[0].start+
        '" data-b="'+segments.at(-1).end+'"':'disabled';
      return '<button '+range+' class="'+(hit.needs_reshoot?'brokenText':'')+'">'+
        t.id+' · '+cueStats(hit)+'</button>';
    }).join('');
    return '<div class="cueRow"><div><strong>'+period(cue)+' 秒</strong><div class="cueText">'+
      esc(cue.text)+'</div></div><div>'+hits+'</div></div>';
  });
  $('subtitleTitle').textContent=data.source+' · '+rows.length+' 条字幕 · '+flagged+
    ' 处与崩坏区重叠 · 跳过 '+data.errors.length+' 块';
  const errors=data.errors.map(e=>'<div class="reviewText">第 '+e.block+' 块已跳过 · '+esc(e.error)+'</div>');
  $('cueList').innerHTML=errors.join('')+rows.join('');
}
function cueDetails(id,a,b) {
  const found=new Map();
  for(let i=a;i<=b;i++) {
    for(const {cue,hit,segment} of cueIndex.get(key(id,i))||[]) {
      const match=found.get(cue) || {hit,seconds:0};
      match.seconds+=segment.overlap_seconds;
      found.set(cue,match);
    }
  }
  return [...found].map(([cue,{hit,seconds}])=>
    '<div class="cueDetail"><strong class="cueText">'+esc(cue.text)+'</strong><br>'+
    period(cue)+' 秒 · 与选区重叠 '+Number(seconds.toFixed(6))+' 秒<br><span class="'+
    (hit.needs_reshoot?'brokenText':'')+'">整条字幕 · '+cueStats(hit)+'</span></div>').join('');
}
function renderTracks() {
  drawSubtitles();
  const {step,usable_score}=report.params;
  const max=Math.max(...report.takes.map(t=>t.metadata.duration));
  const size=Math.max(...report.takes.map(t=>t.timeline.length));
  const unit=Math.max(1,Math.min(4,Math.ceil(size/12)))*step;
  const ticks=[];
  for(let n=0;n*unit<max-unit*.45;n++)
    ticks.push('<span style="left:'+100*n*unit/max+'%">'+fmt(n*unit)+'s</span>');
  ticks.push('<span style="right:0">'+fmt(Math.round(max*100)/100)+'s</span>');
  const rows=report.takes.map(t=>{
    const m=t.metadata, id=t.id, open=expanded.has(id);
    const audio=m.audio_tracks.length?m.audio_tracks.length+' 音轨':'无音轨';
    const meta=fmt(Math.round(m.duration*100)/100)+'s · '+m.width+'×'+m.height+' · '+(m.fps?fmt(m.fps)+'fps':'帧率未知')+' · '+audio;
    const cells=t.timeline.map((r,i)=>{
      const mark=marked[key(id,i)];
      const covered=cueIndex.has(key(id,i))?' subtitled':'';
      return '<button class="cell '+r.state+covered+'" style="width:'+100*(r.end-r.start)/max+'%" data-take="'+id+'" data-i="'+i+
       '" data-mark="'+(mark||'')+'" aria-label="'+id+' '+period(r)+'秒 '+r.score+'分 '+states[r.state]+'">'+
       (mark?icon(mark==='lock'?'lock':'ban'):r.score)+'</button>';
    }).join('');
    const ranges=['usable','review','broken'].map(state=>{
      let list=t.intervals[state].map(r=>'<button data-range="'+id+'" data-a="'+r.start+'" data-b="'+r.end+'">'+period(r)+' 秒</button>').join('');
      return '<div class="rangeLine"><span class="'+state+'Text">'+states[state]+'</span>'+(list||'无')+'</div>';
    }).join('');
    const audioInfo=m.audio_tracks.map((a,i)=>'音轨 '+(i+1)+' · '+a.codec+' · '+a.channels+' 声道 · '+a.sample_rate+' Hz').join(' / ');
    return '<div class="track"><button class="source" data-toggle="'+id+'" aria-expanded="'+open+'" title="查看区间及元数据">'+
      '<img src="'+t.thumbnail+'" alt=""><div><strong title="'+esc(t.path)+'"><b style="--source:'+color(id)+'">'+id+'</b>'+esc(t.path)+
      '</strong><small>'+meta+'</small></div></button><div class="cells" data-track="'+id+'">'+cells+'</div>'+
      '<button class="avg '+(open?'open':'')+'" data-toggle="'+id+'" aria-expanded="'+open+'" aria-label="'+id+' 展开或收起区间">'+
      t.score.toFixed(1)+icon('down')+'</button></div>'+
      '<div class="trackdetails" '+(open?'':'hidden')+'>'+ranges+'<span>'+esc([t.path,meta,m.codec,audioInfo,...t.warnings].filter(Boolean).join(' · '))+'</span></div>';
  }).join('');
  $('tracks').innerHTML='<div class="trackgrid" style="--width:'+size*33+'px"><div class="track head">'+
    '<div class="source">视频素材 · 点击展开区间</div><div class="axis" style="--tick:'+100*step/max+'%">'+
    ticks.join('')+'</div><div class="avg">均分</div></div>'+rows+'</div>';
  $('count').textContent=report.takes.length;
  $('params').textContent='每片 '+step+' 秒 · 可用线 '+usable_score+' 分';
  const face=report.takes.some(t=>t.face_status==='unavailable')?'人脸检测不可用，已跳过人脸评分。':'';
  $('notes').textContent=face+(demo?'演示含削波测试音，默认静音。':'')+'按住 Shift 点击可连选。';
  if(selection) highlight();
  showSource();
}
function details(t,i) {
  const r=t.timeline[i];
  return '<div class="selectionTitle"><strong>'+t.id+' · '+period(r)+' 秒</strong><b class="'+r.state+'Text">'+r.score+' 分 · '+
    states[r.state]+'</b>'+esc(r.tags.join(' / '))+'</div>'+esc(r.reasons.join('。'))+
    (r.reference_score!=null?'<div class="matchDetail">代表帧 '+fmt(r.reference_time)+' 秒 · 参考匹配 '+fmt(r.reference_score)+' 分</div>':'')+
    cueDetails(t.id,i,i);
}
function highlight() {
  const {id,a,b}=selection;
  document.querySelectorAll('.cell.selected').forEach(el=>el.classList.remove('selected'));
  const t=takeFor(id);
  const part=t.timeline.slice(a,b+1);
  const cells=document.querySelectorAll('.cell[data-take="'+id+'"]');
  for(let j=a;j<=b;j++) cells[j].classList.add('selected');
  $('selection').innerHTML=a===b?details(t,a):
    '<div class="selectionTitle"><strong>'+id+' · '+fmt(part[0].start)+'–'+fmt(part.at(-1).end)+' 秒</strong>'+part.length+
    ' 片 · '+fmt(part.at(-1).end-part[0].start)+' 秒</div>锁定后整段保留，排除后所有候选均跳过此段。'+cueDetails(id,a,b);
  $('inspector').hidden=false;
  for(const mark of ['lock','exclude'])
    $(mark).setAttribute('aria-pressed',part.every((_,i)=>marked[key(id,a+i)]===mark));
  $('clear').disabled=!part.some((_,i)=>marked[key(id,a+i)]);
  const badges=[];
  for(const mark of ['lock','exclude']) {
    for(const [take,start,end] of rules(mark)) {
      badges.push('<button data-range="'+take+'" data-a="'+start+'" data-b="'+end+'">'+
        (mark==='lock'?'已锁定':'已排除')+' '+take+' '+fmt(start)+'–'+fmt(end)+'s</button>');
    }
  }
  $('marks').innerHTML=badges.join('');
  $('marks').hidden=!badges.length;
}
function select(id,a,b) {
  anchor=a;
  selection={id,a:Math.min(a,b),b:Math.max(a,b)};
  highlight();
}
function changeMark(mark) {
  const {id,a,b}=selection;
  for(let i=a;i<=b;i++) {
    if(mark) marked[key(id,i)]=mark;
    else delete marked[key(id,i)];
  }
  renderTracks();
  needPlans();
  remember();
}
for(const type of ['lock','exclude','clear']) $(type).onclick=()=>changeMark(type==='clear'?null:type);
$('workspace').addEventListener('click',e=>{
  const button=e.target.closest('button');
  if(!button) return;
  const {plan,toggle,take,i,range,a,b}=button.dataset;
  if(plan!==undefined && !dirty) action(()=>preview(Number(plan)));
  if(toggle) {
    if(expanded.has(toggle)) expanded.delete(toggle); else expanded.add(toggle);
    renderTracks();
  }
  if(take) {
    select(take,e.shiftKey && selection?.id===take?anchor:Number(i),Number(i));
    $('tip').hidden=true;
    $('inspector').scrollIntoView({block:'nearest'});
  }
  if(range) {
    const timeline=takeFor(range).timeline;
    select(range,timeline.findIndex(r=>r.start===+a),timeline.findIndex(r=>r.end===+b));
    document.querySelector('.cell.selected')?.scrollIntoView({block:'nearest',inline:'nearest'});
    $('inspector').scrollIntoView({block:'nearest'});
  }
});
$('tracks').onpointermove=e=>{
  const cell=e.target.closest('.cell'), tip=$('tip');
  if(!cell || e.pointerType==='touch') {tip.hidden=true;return;}
  tip.innerHTML=details(takeFor(cell.dataset.take),Number(cell.dataset.i));
  tip.hidden=false;
  tip.style.left=Math.max(6,Math.min(innerWidth-tip.offsetWidth-8,e.clientX+12))+'px';
  tip.style.top=(e.clientY>tip.offsetHeight+20?e.clientY-tip.offsetHeight-14:e.clientY+16)+'px';
};
$('tracks').onpointerleave=()=>{$('tip').hidden=true;};
window.addEventListener('scroll',()=>{$('tip').hidden=true;},true);
$('target').oninput=needPlans;
$('planForm').onsubmit=e=>{e.preventDefault();action(()=>assemblePlans());};
$('settings').onclick=()=>{
  $('step').value=report.params.step;
  $('threshold').value=report.params.usable_score;
  $('settingsDialog').showModal();
};
$('settingsForm').onsubmit=e=>{
  e.preventDefault();
  $('settingsDialog').close();
  const step=Number($('step').value);
  action(()=>loadGroup({pid,demo,shot,params:{step,usable_score:Number($('threshold').value)},
    weighted:$('refWeight').checked,marked:step===report.params.step?marked:{},target:$('target').checkValidity()?Number($('target').value):6}));
};
$('demo').onclick=()=>action(()=>importGroup(null));
$('import').onclick=()=>$('importDialog').showModal();
$('drop').onclick=()=>$('files').click();
$('drop').ondragover=e=>e.preventDefault();
function startImport(files) {
  if(!files.length) return;
  $('importDialog').close();
  action(()=>importGroup([...files]));
}
$('drop').ondrop=e=>{e.preventDefault();startImport(e.dataTransfer.files);};
$('files').onchange=()=>{startImport($('files').files);$('files').value='';};
action(async()=>{
  let saved;
  try {saved=JSON.parse(localStorage.getItem('tm-workspace'));} catch {}
  if(saved && /^[a-f0-9]{32}$/.test(saved.pid)) {
    try {await loadGroup(saved);return;}
    catch(e) {if(e.status!==404) throw e;}
  }
  await importGroup(null);
});

function drawBoard() {
  const b=master.board;
  $('board').hidden=!b;
  if(!b) return;
  const tab=(id,text)=>'<button data-shot="'+esc(id)+'" aria-pressed="'+(shot===id)+'">'+esc(text)+'</button>';
  $('shotList').innerHTML=tab('','全部素材')+b.shots.map(s=>{
    const n=Object.values(b.groups).filter(v=>v===s.id).length;
    return tab(s.id,s.id+' · '+s.target+' 秒 · '+n+' 条');
  }).join('');
  const current=b.shots.find(s=>s.id===shot);
  $('shotInfo').textContent=current?
    '台词　'+(current.dialogue||'—')+'　　人物　'+(current.characters||'—')+'　　备注　'+(current.notes||'—'):
    '当前使用全部素材。点击镜号，仅用对应素材拼镜。';
  $('assignment').innerHTML=master.takes.map(t=>'<label>'+esc(t.id+' · '+t.path)+
    '<select name="'+t.id+'"><option value="">未归组</option>'+b.shots.map(s=>
      '<option value="'+esc(s.id)+'" '+(b.groups[t.id]===s.id?'selected':'')+'>'+esc(s.id)+'</option>').join('')+
    '</select></label>').join('')+'<button class="primary">应用归组</button>';
}
async function applyBoard(board) {
  master.board=board;
  const ids=Object.values(board.groups);
  const next=ids.includes(shot)&&shot?shot:board.shots.find(s=>ids.includes(s.id))?.id;
  await showGroup(next||'');
  if(!next) $('board').querySelector('details').open=true;
}
function drawReference() {
  const ref=report.reference;
  $('refPanel').hidden=!ref;
  $('refImport').textContent=ref?'更换参考图':'导入参考图';
  if(!ref) {
    $('refThumb').removeAttribute('src');
    return;
  }
  $('refName').textContent=ref.source;
  $('refMethod').textContent=ref.method;
  $('refThumb').src=endpoint('media/reference.png?v='+report.analysis_id);
  $('refMatches').innerHTML=report.takes.map(t=>{
    const m=t.reference, row=t.timeline[m.best_index];
    return '<button data-range="'+t.id+'" data-a="'+row.start+'" data-b="'+row.end+'" title="选中最佳匹配所在片段">'+
      '<b style="color:'+color(t.id)+'">'+t.id+'</b>首帧 '+fmt(m.first_frame_score)+' 分 · 最佳 '+fmt(m.best_time)+
      ' 秒 / '+fmt(m.best_score)+' 分</button>';
  }).join('');
}
async function changeReference(file) {
  stage(file?'在本机逐片对比参考图…':'正在移除参考图…');
  if(file) {
    if(file.size>8*1024**2) throw Error('参考图不能超过 8 MiB');
    await api(endpoint('reference?name='+encodeURIComponent(file.name)),file);
  } else {
    await api(endpoint('reference'),{},false,'DELETE');
  }
  await loadGroup({pid,demo,shot,params:report.params,marked,
    weighted:!!file && $('refWeight').checked,target:Number($('target').value)||6});
}
$('refImport').onclick=()=>$('refFile').click();
$('refFile').onchange=()=>{
  const file=$('refFile').files[0];
  $('refFile').value='';
  if(file) action(()=>changeReference(file));
};
$('refClear').onclick=()=>action(()=>changeReference(null));
$('refWeight').onchange=needPlans;

$('srtImport').onclick=()=>$('srtFile').click();
$('srtFile').onchange=()=>{
  const file=$('srtFile').files[0];
  $('srtFile').value='';
  if(!file) return;
  action(async()=>{
    stage('按源片时间对齐字幕…');
    const data=await api(endpoint('subtitles?name='+encodeURIComponent(file.name)),file);
    master.subtitles=report.subtitles=data;
    renderTracks();
    $('subtitlePanel').open=true;
    await refreshReshoots();
  });
};
$('clearSrt').onclick=()=>action(async()=>{
  stage('移除字幕对齐信息…');
  await api(endpoint('subtitles'),{},false,'DELETE');
  delete master.subtitles;
  delete report.subtitles;
  renderTracks();
  await refreshReshoots();
});
$('boardImport').onclick=()=>$('boardFile').click();
$('boardFile').onchange=()=>{
  const file=$('boardFile').files[0];
  $('boardFile').value='';
  if(!file) return;
  action(async()=>{
    stage('读取分镜表…');
    await applyBoard(await api(endpoint('storyboard?name='+encodeURIComponent(file.name)),file));
  });
};
$('shotList').onclick=e=>{
  const tab=e.target.closest('[data-shot]');
  if(tab) action(()=>showGroup(tab.dataset.shot));
};
$('assignment').onsubmit=e=>{
  e.preventDefault();
  const map=Object.fromEntries(new FormData(e.target));
  action(async()=>{
    stage('更新素材归组…');
    await applyBoard(await api(endpoint('assign'),map));
  });
};

function quoteParams() {
  return {plan_id:plans.plan_id,index:chosen,cost:Number($('price').value),
    generation_seconds:Number($('seconds').value)};
}
async function updateCost() {
  const version=++quoteVersion;
  $('savings').textContent='计算中…';
  if(!$('pricing').checkValidity()) {
    $('savings').textContent='请检查非负积分和大于零的生成时长';
    return;
  }
  try {
    const data=await api(endpoint('estimate'),quoteParams());
    if(version!==quoteVersion) return;
    $('savings').textContent='回收 '+data.recovered_seconds+' 秒 · 避免重生成 '+data.avoided_generations+
      ' 次 · 估算节省 '+data.estimated_savings+' 积分';
    $('formula').textContent=data.formula;
  } catch(e) {if(version===quoteVersion) $('savings').textContent=e.message;}
}
$('pricing').oninput=updateCost;
$('pricing').onsubmit=e=>e.preventDefault();
$('formats').onclick=e=>{
  const format=e.target.closest('button')?.dataset.format;
  if(!format||dirty||!plans||!$('pricing').reportValidity()||!$('fps').reportValidity()) return;
  action(async()=>{
    stage('导出方案 '+letter(chosen)+' · '+format.toUpperCase()+'…');
    const blob=await api(endpoint('export'),{...quoteParams(),format,fps:Number($('fps').value)},true);
    const link=document.createElement('a');
    link.href=URL.createObjectURL(blob);
    link.download='TakeMiner-'+letter(chosen)+'.'+format;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(()=>URL.revokeObjectURL(link.href),60000);
  });
};
