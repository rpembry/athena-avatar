'use strict';
const $ = (id) => document.getElementById(id);
// The server enforces account permissions. Older pages may lack this hint.
const localOnly = !demoMode && document.querySelector('meta[name="studio-paid"]')?.content === 'no';
const stage = $('studio'),
  canvas = $('view'),
  pen = canvas.getContext('2d', { alpha: false });
const looks = [
  ['everyday', 'Everyday', 'Knit sweater', 'everyday', '39% 100%'],
  ['strategist', 'Strategist', 'Blazer', 'strategist', '72% 100%'],
  ['astronaut', 'Astronaut', 'Flight suit', 'pilot', '21% 100%'],
  ['cartographer', 'Cartographer', 'Cloak', 'cartographer', '74% 98%'],
];
let selected = 0,
  lastDraw = 0,
  base,
  poses = [],
  loaded = false;
let socket,
  online = false,
  current = 0,
  phase = 'connecting',
  call = false,
  captions = true,
  muted = false;
let ac,
  volume,
  source,
  recorder,
  mic,
  worklet,
  micEpoch = 0;
let messageCount = 0,
  answer,
  turn = null,
  spent = 0,
  incomplete = 0,
  tab = 'ward';
let pieces = [],
  heard = false,
  noise = 0.002,
  quiet = 0,
  onset = 0,
  barging = false,
  voiceProposal = null,
  reviewAtOnset = false;
const micIcon = $('talk').querySelector('svg').innerHTML;
const stopIcon = '<rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor"/>';
const waveIcon = $('waves').getAttribute('d');
const statusText = {
  connecting: 'Getting ready',
  idle: 'Ready',
  permission: 'Allow microphone',
  listening: 'Listening',
  waiting: 'Thinking',
  speaking: 'Speaking',
  stopping: 'Stopping',
  offline: 'Disconnected',
};
const buttons = [];
// Microphone retries never become design messages or completed chat turns.
let retryTimer, lastRetry = -Infinity;
function clearRetry(){
  if(retryTimer){
    clearTimeout(retryTimer);
    retryTimer=null;
    $('alert').hidden=true;
    $('alert').textContent='';
  }
}
function microphoneNotice(m){
  if(turn?.inputRow?.isConnected){
    turn.inputRow.remove();
    messageCount=Math.max(0,messageCount-1);
    $('count').textContent=messageCount || '';
  }
  answer?.parentElement?.remove();
  answer=null;
  $('empty').hidden=!!$('history').querySelector('.msg');
  if (m.reason==='unavailable') {
    releaseMic();
    alertUser('Speech recognition is unavailable. Type a message or try again later.');
    return;
  }
  const now=performance.now();
  if(call && (heard || now-lastRetry < 15000))return;
  lastRetry=now;
  alertUser(call?'Still listening. Try speaking closer to the mic.':'No clear speech detected. Try Talk again or type a message.');
  retryTimer=setTimeout(clearRetry,3200);
}
function alertUser(s = '') {
  clearRetry();
  $('alert').hidden = !s;
  $('alert').textContent = s;
}
function state(next) {
  phase = next;
  stage.dataset.state = next;
  const openMic = !!(mic && call);
  stage.dataset.listening = String(openMic || next === 'listening');
  $('status').textContent = openMic && next === 'speaking' ? 'Speaking · mic on'
    : openMic && next === 'waiting' ? 'Thinking · mic on'
    : barging && openMic ? 'Listening' : statusText[next];
  const busy = ['waiting', 'speaking'].includes(next);
  const recording = next === 'listening';
  const idle = next === 'idle';
  const blocked = !loaded || !online || ['stopping', 'permission'].includes(next);
  $('talk').disabled = blocked;
  $('preview').disabled = blocked || !idle || call;
  if (localOnly) {
    // Keep the second button available to discard one-shot recordings.
    $('call').hidden = !recording;
    $('talk').style.gridColumn = recording ? '' : '1 / -1';
  }
  $('call').disabled = !call && (blocked || (!idle && !recording && !busy));
  $('talk').classList.toggle('stop', busy);
  $('talk').querySelector('span').textContent = busy ? 'Interrupt' : recording ? 'Send' : 'Talk';
  $('talk').querySelector('svg').innerHTML = busy ? stopIcon : micIcon;
  $('call').classList.toggle('live', call || recording);
  $('call').querySelector('span').textContent = call
    ? 'End call'
    : recording
      ? 'Cancel'
      : 'Start call';
  $('call').title = call
    ? 'End call and release microphone'
    : recording
      ? 'Discard recording'
      : 'Keep the mic on and interrupt by speaking';
  $('reset').disabled = !online || next === 'stopping';
  $('text').disabled = recording || next === 'permission';
  $('tip').textContent = {
    connecting: 'Loading the local avatar…',
    offline: 'Reconnecting to the local avatar…',
    idle: 'Talk records one message. Start call sends when you pause.',
    permission: 'Your browser will ask for microphone access.',
    listening: call
      ? 'Listening for your turn. Pause to send, or choose End call.'
      : 'Choose Send to share with OpenAI or Cancel to discard.',
    waiting: call ? 'Mic on. Speak to interrupt while I think.' : turn?.sample ? 'Rendering the recorded greeting on this device. No voice charge.' : 'Waiting for a reply. Press Esc to interrupt.',
    speaking: call
      ? 'Mic on. Just speak to interrupt. Pause to send your next message.'
      : 'You can interrupt or pick another role.',
    stopping: barging ? 'Listening. Keep speaking.' : 'Finishing the turn…',
  }[next];
  if (demoMode || localOnly) {
    if (idle) $('tip').textContent = localOnly
      ? 'Talk accepts local commands. Preview plays a recording. Live chat and paid designs are off.'
      : 'Try “Wear the astronaut suit” or “Make it snow.”';
    if (recording && !call) $('tip').textContent = 'Send to the local recognizer or cancel with Esc.';
    if (next === 'waiting') $('tip').textContent = turn?.sample ? 'Playing the recorded preview…' : 'Checking your local command…';
  }
  refreshInput();
}
function refreshInput() {
  $('send').disabled =
    !online ||
    !loaded ||
    !$('text').value.trim() ||
    !['idle', 'speaking', 'waiting'].includes(phase);
}
function panel(name) {
  const changed=tab!==name;
  if (demoMode && name === 'photos') return;
  tab = name;
  $('ward').setAttribute('aria-pressed', name === 'ward');
  $('chat').setAttribute('aria-pressed', name === 'chat');
  $('closet').hidden = name !== 'ward';
  $('thread').hidden = name !== 'chat';
  $('photos').hidden=name!=='photos';
  $('photosTab').setAttribute('aria-pressed', name==='photos');
  if(changed && !demoMode && (name==='photos'||name==='ward'))window.gallery?.review();
  $('history').scrollTop = $('history').scrollHeight;
}
$('photosTab').onclick=()=>panel('photos');
$('ward').onclick = () => panel('ward');
$('chat').onclick = () => panel('chat');
function choose(idx) {
  selected = idx;
  window.studio?.role?.(idx);
  buttons.forEach((b, j) => b.setAttribute('aria-pressed', j === idx));

}
for (const [i, [key, name, desc, file, pos]] of looks.entries()) {
  const url = '/swatch/'+file;
  const b = document.createElement('button');
  b.className = 'look';
  b.innerHTML =
    '<div class="thumb"></div><div class="copy"><strong>' +
    name +
    '</strong><small>' +
    desc +
    '</small></div><svg viewBox="0 0 24 24"><path d="m4 12 5 5 11-11" stroke-width="2.6"/></svg>';
  b.querySelector('.thumb').style.backgroundImage = 'url(' + studioPath(url) + ')';
  b.querySelector('.thumb').style.backgroundPosition = pos;
  b.onclick = () => choose(i);
  buttons.push(b);
  $('looks').append(b);
}
choose(0);
function logMessage(who, text, kind = '') {
  $('empty').hidden = true;
  let row = document.createElement('div');
  row.className = 'msg ' + kind;
  const label = document.createElement('b'),
    value = document.createElement('span');
  label.textContent = who;
  value.textContent = text;
  row.append(label, value);
  $('history').append(row);
  $('history').scrollTop = $('history').scrollHeight;
  if (kind === 'user') $('count').textContent = ++messageCount;
  return value;
}
function money(v) {
  return '$' + v.toFixed(5);
}
function totals(t) {
  $('tabCost').textContent = money(spent) + (incomplete ? ' + ?' : '');
  $('sessionCost').textContent = $('tabCost').textContent;
  $('totalCost').textContent = money(t.usd) + (t.gaps || t.pending ? ' + ?' : '');
  $('receipts').textContent =
    t.turns +
    ' live requests' +
    (t.gaps || t.pending ? ' · ' + (t.gaps + t.pending) + ' unconfirmed' : ' · token estimates');
}
function image(url) {
  const img = new Image();
  img.src = studioPath(url);
  return img.decode().then(() => img);
}
// Motion files are length-prefixed JPEG sequences. The first complete
// frames can play while later frames are still crossing a slow connection.
function readMotion(path,{stream=true,signal}={}){
  return new Promise((resolve,reject)=>{
    const frames=[];
    (async()=>{
      const response=await fetch(studioPath(path),{cache:'no-store',signal});
      if(!response.ok)throw Error('Motion unavailable');
      let tail=new Uint8Array();
      function append(chunk){
        let bytes=chunk;
        if(tail.length){
          bytes=new Uint8Array(tail.length+chunk.length);
          bytes.set(tail);bytes.set(chunk,tail.length);
        }
        const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
        let i=0;
        while(i+4<=bytes.length){
          const n=view.getUint32(i,true);
          if(!n||n>800000)throw Error('Invalid frame');
          if(i+4+n>bytes.length)break;
          frames.push(new Blob([bytes.subarray(i+4,i+4+n)],{type:'image/jpeg'}));
          i+=4+n;
        }
        tail=bytes.slice(i);
        if(stream&&frames.length>=8)resolve(frames);
      }
      if(response.body?.getReader){
        const reader=response.body.getReader();
        try{
          for(;;){
            const {done,value}=await reader.read();
            if(done)break;
            append(value);
          }
        }catch(e){await reader.cancel().catch(()=>{});throw e}
      }else append(new Uint8Array(await response.arrayBuffer()));
      if(!frames.length||tail.length)throw Error('Incomplete motion');
      resolve(frames);
    })().catch(reject);
  });
}

let starterTask,extras;
function starterMotion(){
  if(!starterTask)starterTask=readMotion('gestures/0.bin').catch(e=>{starterTask=null;throw e});
  return starterTask;
}
function stopExtraMotion(){
  extras?.abort();extras=null;
}
function requestGesture(i){
  if(!i||!poses.length||poses[i]!==poses[0]||extras||!window.studio?.usesStarter())return;
  const owner=poses,controller=extras=new AbortController();
  readMotion('gestures/'+i+'.bin',{stream:false,signal:controller.signal}).then(frames=>{
    if(!controller.signal.aborted)owner[i]=frames;
  }).catch(()=>{}).finally(()=>{if(extras===controller)extras=null});
}
let readySignal;
window.openStudio=async function(key,progress){
  const connected=new Promise(resolve=>{readySignal=resolve});
  connect();
  await startWorld(key,progress);
  if(!online){
    progress('Connecting to the studio');
    let timeout;
    try{
      await Promise.race([connected,new Promise((_,reject)=>{timeout=setTimeout(reject,30000)})]);
    }finally{clearTimeout(timeout)}
  }
  if(!online)throw Error('Disconnected');
  loaded=true;
  window.personas?.initialDone();
  state('idle');
  if(key.startsWith('couple:')){
    progress('Preparing the photo and both speakers');
    await window.personas.launchPair(key);
  }
  if(resting)paint(0,resting);
  requestAnimationFrame(tick);
};
const tile=document.createElement('canvas'),edge=document.createElement('canvas');
tile.width=tile.height=edge.width=edge.height=512;
const face=tile.getContext('2d'),mask=edge.getContext('2d');
const gradient=mask.createImageData(512,512);
for(let y=0;y<512;y++)for(let x=0;x<512;x++){
  const d=Math.min(x,511-x,y,511-y);
  const u=Math.max(0,Math.min(1,(d-2)/32));
  gradient.data[(y*512+x)*4+3]=Math.round(255*u*u*(3-2*u));
}
mask.putImageData(gradient,0,0);
let resting,gesture=0,idleFrame=0,decoding=false,idleEpoch=0;
function paint(idx,bitmap){
  if(!bitmap)bitmap=resting;
  if(!bitmap)return;
  face.globalCompositeOperation='copy';
  face.drawImage(bitmap,0,0);
  face.globalCompositeOperation='destination-in';
  face.drawImage(edge,0,0);
  window.studio.paint(tile);
}
function drawResting(){paint(0,resting)}
function nextGesture(){
  let candidates=phase==='listening'?[2,3,0,3,1]:phase==='waiting'?[4,5]:[0,1,2,0,1];
  candidates=candidates.filter(k=>k!==gesture);
  const wanted=candidates[Math.floor(Math.random()*candidates.length)];
  if(call||turn||phase==='listening')requestGesture(wanted);
  gesture=wanted;
  idleFrame=0;
}
async function breathe(now){
  if(document.hidden||decoding||now-lastDraw<39)return;
  if(window.fullframe.paint(null,false)){
    lastDraw=now;
    return;
  }
  if(!poses.length)return;
  decoding=true;
  const epoch=idleEpoch;
  lastDraw=now-Math.min(15,Math.max(0,now-lastDraw-40));
  try{
    const bitmap=await createImageBitmap(poses[gesture][idleFrame]);
    if(epoch===idleEpoch && (!turn || turn.start===null)){
      paint(0,bitmap);
      if(phase==='waiting' && gesture<4){
        if(idleFrame<poses[gesture].length/2)idleFrame-=2;
        else idleFrame+=2;
        if(idleFrame<=0)nextGesture();
      }else idleFrame++;
      if(idleFrame>=poses[gesture].length)nextGesture();
    }
    bitmap.close();
  }finally{decoding=false;}
}
function clockAtSpeakers(){
  const stamp=ac.getOutputTimestamp?.();
  if(stamp?.performanceTime>0 && stamp.contextTime>0){
    return Math.min(ac.currentTime,stamp.contextTime+Math.min(.050,Math.max(0,(performance.now()-stamp.performanceTime)/1000)));
  }
  return ac.currentTime-(ac.outputLatency||0);
}
function subtitle(text) {
  $('caption').hidden = !captions || !text;
  $('caption').firstElementChild.textContent = text || '';
}
function showWords(t, seconds) {
  if (!t.text?.trim()) return;
  // The Realtime API streams text ahead of the wave. Only display enough
  // words for the audio that has reached the speakers.
  const words = t.text.trim().split(/\s+/);
  // Until a receipt provides the final speech duration, estimate the
  // rate conservatively. Network delivery is faster than actual playback.
  const duration = t.duration || (t.ended ? t.rxSamples / 24000 : 0);
  const rate = duration ? words.length / duration : 2.8;
  const limit = Math.max(t.shown, Math.min(words.length, Math.ceil((seconds + 0.22) * rate)));
  if (limit === t.shown && t.lastText === t.text) return;
  t.shown = limit;
  t.lastText = t.text;
  const excerpt = words.slice(0, limit).join(' ');
  answer.textContent = excerpt;
  if (tab === 'chat') $('history').scrollTop = $('history').scrollHeight;
  const slice = words.slice(Math.floor((limit - 1) / 8) * 8, limit);
  subtitle(slice.join(' '));
}
function tick(now) {
  const t = turn;
  if (t && t.start !== null) {
    const clock = clockAtSpeakers();
    while (t.scheduled.length && t.scheduled[0].when <= clock+.012) {
      const q = t.scheduled.shift();
      paint(q.pose, q.bitmap);
      q.bitmap?.close();
      lastDraw = now;
      showWords(t, q.offset);
    }
    if (t.ended && t.next === t.received && !t.scheduled.length && clock >= t.until) {
      if (t.text) answer.textContent = t.text;
      finishTurn();
    }
  } else breathe(now);
  requestAnimationFrame(tick);
}
async function ensureAudio() {
  if (!ac) {
    ac = new AudioContext({ sampleRate: 24000, latencyHint: 'interactive' });
    volume = ac.createGain();
    volume.gain.value = muted ? 0 : 1;
    volume.connect(ac.destination);
  }
  if (ac.state !== 'running') await ac.resume();
}
function schedule(t) {
  if (turn !== t) return;
  if (t.start === null) {
    const remote=location.protocol==='https:';
    const minFrames=t.sample || remote || window.studio.context('sample').profile!=='avatar' ? 30 : 18;
    if (!t.ended && t.ready.size < minFrames) return;
    if (!t.ready.has(0)) {
      if (t.ended && !t.received) finishTurn();
      return;
    }
    idleEpoch++;
    // A single gain per turn avoids pumping when the two voices trade places.
    t.gain = 1;
    if (t.paired && !t.sample) {
      let energy=0,count=0;
      for (const {samples} of t.ready.values()) {
        for (const pcm of samples) {
          const v=pcm/32768;
          if (Math.abs(v)>.005) {energy+=v*v;count++;}
        }
      }
      if (count>1200) t.gain=Math.max(.55,Math.min(1.8,.11/Math.sqrt(energy/count)));
    }
    t.start = ac.currentTime + 0.075;
    t.until = t.start;
    state('speaking');
  }
  while (t.ready.has(t.next)) {
    let frame = t.ready.get(t.next);
    t.ready.delete(t.next++);
    const buf = ac.createBuffer(1, frame.samples.length, 24000);
    const data = buf.getChannelData(0);
    for (let i = 0; i < data.length; i++) {
      const v=frame.samples[i]*t.gain/32768;
      data[i]=t.paired && !t.sample && Math.abs(v)>.88 ?
        Math.sign(v)*(.88+.12*Math.tanh((Math.abs(v)-.88)/.12)) : v;
    }
    const node = ac.createBufferSource();
    node.buffer = buf;
    node.connect(volume);
    if (t.until < ac.currentTime) {
      t.underruns++;
      t.until = ac.currentTime + 0.065;
    }
    const when = t.until;
    // Speaker time can have gaps during network stalls. Keep exact audio
    // intervals independently of the animation clock or decoded frame count.
    let span = t.spans.at(-1);
    if (!span || span.end !== when) {
      span = {when, end: when, offset: t.seconds};
      t.spans.push(span);
    }
    span.end = when + buf.duration;
    node.start(when);
    t.nodes.add(node);
    node.onended = () => t.nodes.delete(node);
    t.scheduled.push({ when, pose: frame.pose, bitmap: frame.bitmap, offset: t.seconds });
    t.seconds += buf.duration;
    t.until += buf.duration;
  }
}
async function receivePacket(bytes) {
  const t = turn,
    header = new DataView(bytes);
  if (!t || header.getUint32(0, true) !== t.id) return;
  const i = header.getUint32(4, true),
    pos = header.getUint16(8, true),
    n = header.getUint16(10, true);
  const samples = new Int16Array(bytes, 12, n);
  t.received++;
  t.rxSamples += n;
  let bitmap;
  try {
    bitmap = await createImageBitmap(new Blob([bytes.slice(12 + 2 * n)], { type: 'image/jpeg' }));
  } catch {
    alertUser('A face frame could not be decoded. Audio will continue.');
  }
  if (turn !== t) {
    bitmap?.close();
    return;
  }
  t.ready.set(i, { pose: pos, samples, bitmap });
  schedule(t);
}
function clearPlayback() {
  window.ensemble?.speaker(null);
  if (!turn) return 0;
  const t = turn;
  turn = null;
  const clock = t.start === null ? 0 : clockAtSpeakers();
  let elapsed = 0;
  for (const span of t.spans) {
    if (clock < span.when) break;
    elapsed = span.offset + Math.min(span.end, clock) - span.when;
  }
  for (const n of t.nodes) {
    try {
      n.stop();
      n.disconnect();
    } catch {}
  }
  for (const f of [...t.ready.values(), ...t.scheduled]) f.bitmap?.close();
  idleEpoch++;
  gesture=call?3:0; idleFrame=0;
  if (loaded) paint(0,resting);
  subtitle('');
  return Math.floor(elapsed * 1000);
}
let nextAction = null;
function finishTurn() {
  if(turn&&!turn.cancelled)window.makeover?.heard?.(turn.id,turn.received>0);
  clearPlayback();
  state('idle');
  window.makeover?.afterTurn();
  if (call) rearm();
}
function interrupt(action = null, reset = false) {
  window.makeover?.clearQueue();
  if (!barging) clearUtterance();
  const ms = clearPlayback();
  if (answer && phase !== 'idle' && !reset && ['waiting', 'speaking'].includes(phase)) {
    answer.textContent =
      answer.textContent === '…' ? 'Interrupted' : answer.textContent.replace(/…+$/, '') + ' …';
  }
  nextAction = action;
  if (online) {
    state('stopping');
    socket.send(JSON.stringify({ type: reset ? 'reset' : 'stop', turn: current, ms }));
  }
}
function send(mode, data, designKind) {
  if (!online || !loaded || window.personas?.isLoading()) return;
  if (window.ensemble?.previewing()) {
    if (mic) endMic();
    alertUser('Choose Use scene or exit the preview before speaking.');
    return;
  }
  alertUser();
  if (!['idle', 'listening'].includes(phase)) return;
  const role = looks[selected];
  const inputRow=mode !== 'sample' && mode!=='event' ?
    logMessage('You', mode === 'text' ? data : 'Voice message', 'user').parentElement : null;
  const speakerName=window.personas?.current()?.name || role[1];
  answer = logMessage(mode==='sample'? 'Preview · '+speakerName : speakerName, '…');
  turn = {
    id: ++current, inputRow,
    sample:mode==="sample",
    // Authorizations only apply to a proposal visible when this utterance began.
    proposal: mode === 'audio' ? voiceProposal : window.makeover?.proposal() ?? null,
    spans: [],
    received: 0,
    next: 0,
    ready: new Map(),
    scheduled: [],
    nodes: new Set(),
    ended: false,
    start: null,
    until: 0,
    rxSamples: 0,
    seconds: 0,
    text: '',
    shown: 0,
    underruns: 0,
  };
  state('waiting');
  const obj = { type: mode, turn: current, role: role[0] };
  if (mode === 'text') obj.text = data;
  if (mode === 'text' && designKind) obj.designKind=designKind;
  if (mode === 'audio') obj.pcm = data;
  Object.assign(obj,window.studio.context(mode));
  const cast = window.ensemble?.context();
  if (cast) {
    obj.ensemble = cast;turn.paired=cast.slots.length===2;
    const pair=window.ensemble.outfitTarget(0)?.pair;
    if(pair)obj.pair={id:pair.id,revision:pair.revision};
  }
  else if (window.personas?.active()) obj.persona=window.personas.active();
  if (turn.proposal) {
    const {kind,code,generated,backend,review,heard}=turn.proposal;
    obj.proposal={kind,code,generated,backend,review,heard:mode==='audio'?reviewAtOnset:heard};
  }
  if (call && mic) clearUtterance();
  socket.send(JSON.stringify(obj));
  return true;
}
function connect() {
  if (leaving) return;
  const ws = new WebSocket((location.protocol==='https:'?'wss://':'ws://') + location.host + studioPath('/live'));
  socket = ws;
  ws.binaryType = 'arraybuffer';
  ws.onmessage = (e) => {
    if (socket !== ws) return;
    if (e.data instanceof ArrayBuffer) {
      receivePacket(e.data);
      return;
    }
    const m = JSON.parse(e.data);
    if (m.type === 'ready') {
      online = true;
      readySignal?.();readySignal=null;
      totals(m.totals);
      if (loaded) { state('idle'); if (!demoMode) window.gallery?.review(); }
      return;
    }
    if (m.type === 'catalog_changed') {
      if (!demoMode && loaded) window.gallery.review(true);
      return;
    }
    if (m.type === 'usage') {
      if (turn && turn.id === m.turn) turn.duration = m.duration;
      if (m.usd == null) incomplete++;
      else spent += m.usd;
      $('lastCost').textContent = m.usd == null ? 'Unconfirmed' : money(m.usd);
      totals(m.totals);
      return;
    }
    if (m.type === 'notice') {
      logMessage('', m.text, 'note');
      alertUser(m.text);
      return;
    }
    if (m.type === 'reset' || m.type === 'stopped') {
      if (phase !== 'stopping' || (m.type === 'stopped' && m.turn !== current)) return;
      if (m.type === 'reset') {
        $('history')
          .querySelectorAll('.msg')
          .forEach((n) => n.remove());
        $('empty').hidden = false;
        messageCount = 0;
        $('count').textContent = '';
        answer = null;
        $('text').value = '';
        alertUser();
      }
      totals(m.totals);
      state('idle');
      const action = nextAction;
      nextAction = null;
      if (action) action();
      else if (call) rearm();
      return;
    }
    if (['saved','photo','look'].includes(m.type)) {window.studio.message(m);return;}
    if (!turn || m.turn !== turn.id) return;
    if (m.type === 'mic_notice') {
      microphoneNotice(m);
      return;
    }
    if (m.type === 'speaker') {
      if (window.ensemble?.speaker(m.slot, m.name, m.voice)) {
        answer.previousElementSibling.textContent = m.name + (turn.sample ? ' · Preview' : '');
      }
      return;
    }
    if (m.type === 'control') {
      if (localOnly && ['draft', 'generate'].includes(m.action)) {
        answer.textContent = 'Paid designs are off for this account. Choose a saved look or upload a photo.';
        window.studio.notice(answer.textContent);
        return;
      }
      answer.textContent = m.note;
      window.makeover.control(m, turn.proposal);
      if (m.action === 'visibility' && !demoMode && m.changed) window.gallery.visibilityChanged(m);
      return;
    }
    if (m.type === 'transcript') turn.text = m.text;
    if (m.type === 'error') {
      window.makeover?.voiceDisconnected();
      releaseMic();
      clearPlayback();
      answer.textContent = 'Reply interrupted';
      alertUser(m.text);
      state('idle');
      return;
    }
    if (m.type === 'end') {
      turn.cancelled=m.cancelled;
      turn.ended = true;
      schedule(turn);
    }
  };
  ws.onclose = () => {
    if (socket !== ws) return;
    window.makeover?.voiceDisconnected();
    const wasOnline = online;
    online = false;
    nextAction = null;
    releaseMic();
    clearPlayback();
    state('offline');
    if (wasOnline) {
      if (answer?.textContent === '…') answer.textContent = 'Interrupted';
      logMessage('', 'Connection ended. Your next message starts a fresh conversation.', 'note');
    }
    if (!leaving) setTimeout(connect, 2000);
  };
}
function releaseMic() {
  micEpoch++;
  call = barging = false;
  clearUtterance();
  stage.dataset.listening = 'false';
  if (mic) {
    for (const tr of mic.getTracks()) tr.stop();
    mic = null;
  }
  if (recorder) {
    try { volume.disconnect(recorder); } catch {}
    recorder.port.onmessage = null;
    recorder.disconnect();
    recorder = null;
  }
  if (source) {
    source.disconnect();
    source = null;
  }
  stage.style.setProperty('--level', 0);
}
function clearUtterance() {
  pieces = [];
  heard = false;
  quiet = onset = 0;
  voiceProposal = null;
}
function captureReview() {
  voiceProposal = window.makeover?.proposal() ?? null;
  reviewAtOnset = voiceProposal?.heard===true;
}
function listen() {
  if (!mic || !online) return;
  clearUtterance();
  noise = .001;
  if (!call) captureReview();
  state('listening');
}
function rearm() {
  // Stay live across the last frame. Do not discard an onset at the boundary.
  if (call && mic && phase === 'idle') state('listening');
}
function resumeAfterStop() {
  barging = false;
  if (!call || !mic) return;
  state('listening');
  if (quiet >= 36) sendWhenQuiet();
}
function sendWhenQuiet() {
  // Preserve 300 ms of the natural tail. A delayed stop acknowledgment may
  // arrive after the person has already finished their next utterance.
  pieces.splice(-(quiet - 15));
  submitAudio();
}
function receiveMic({data}) {
  if (!mic || !mic.getAudioTracks()[0].enabled) return;
  const replying = call && turn && (phase === 'speaking' || phase === 'waiting');
  if (phase !== 'listening' && !replying && !barging) return;
  const {pcm, rms, voiced, echo} = data;
  stage.style.setProperty('--level', echo ? 0 : Math.min(1, rms * 18));
  if (call && echo) pcm.fill(0);
  pieces.push(pcm);
  if (call) {
    // Allow a quiet near-field voice in a quiet room. Keep the stricter
    // barge-in threshold whenever the speakers may still be active.
    const floor = Math.max(replying && !muted ? .011 : .0018, noise * 3.1);
    if (!heard) {
      const speech = voiced && !echo && rms > floor;
      if (!echo && !voiced) noise = Math.min(.014, .975 * noise + .025 * Math.min(.03,rms));
      if (speech && !onset) {
        clearRetry();
        captureReview();
      }
      onset = speech ? onset + 1 : Math.max(0, onset - 1);
      // Keep a 400 ms ring so the consonant before the voiced onset survives.
      if (pieces.length > 20) pieces.shift();
      if (onset >= (replying && !muted ? 4 : 3)) {
        heard = true;
        if (replying) {
          // Stop locally now, keep recording while the server cancels and
          // trims the old response. Only the matching ack unlocks a new turn.
          barging = true;
          interrupt(resumeAfterStop);
        }
      }
    }
    if (heard) quiet = !echo && rms > Math.max(.0012, noise * 2.2) ? 0 : quiet + 1;
    if (quiet >= 36 && !barging) {
      sendWhenQuiet();
      return;
    }
  }
  if (pieces.length * 1280 >= 16 * 1024 * 1024 - 8192) {
    if (call && !barging) submitAudio();
    else {
      mic.getAudioTracks()[0].enabled = false;
      recorder.port.onmessage = null;
      alertUser('This message has reached the recording limit. Send it or cancel.');
    }
  }
}
async function beginMic(handsFree) {
  if (!online || !loaded || phase !== 'idle') return;
  alertUser();
  const seq = ++micEpoch;
  call = handsFree;
  state('permission');
  try {
    await ensureAudio();
    if (!worklet) worklet = ac.audioWorklet.addModule(studioPath('input.js'));
    await worklet;
    if (seq !== micEpoch) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      video: false,
      audio: {
        channelCount: 1,
        autoGainControl: true,
        noiseSuppression: true,
        echoCancellation: true,
      },
    });
    if (seq !== micEpoch) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    mic = stream;
    mic.getAudioTracks()[0].onended = () => {
      if (seq !== micEpoch) return;
      releaseMic();
      state(turn || phase === 'stopping' ? phase : 'idle');
      alertUser('Microphone disconnected. You can still type.');
    };
    source = ac.createMediaStreamSource(mic);
    recorder = new AudioWorkletNode(ac, 'mic-capture', {
      numberOfInputs: 2, numberOfOutputs: 1, outputChannelCount: [1],
    });
    recorder.port.onmessage = receiveMic;
    source.connect(recorder, 0, 0);
    volume.connect(recorder, 0, 1);
    recorder.connect(ac.destination);
    listen();
    if (call && mic.getAudioTracks()[0].getSettings?.().echoCancellation === false)
      alertUser('Browser echo cancellation is off. Headphones improve interruption detection.');
  } catch (e) {
    if (seq !== micEpoch) return;
    releaseMic();
    state('idle');
    alertUser(
      e.name === 'NotAllowedError'
        ? 'Microphone access is off. Allow it for this page in Chrome, or type a message.'
        : 'No microphone is available. You can still type a message.',
    );
  }
}
function submitAudio() {
  if (!mic || phase !== 'listening') return;
  if (pieces.length < 8 || (call && !heard)) {
    alertUser('Say a few words first, or cancel the recording.');
    return;
  }
  const audio = new Int16Array(pieces.length * 480);
  pieces.forEach((p, i) => audio.set(p, i * 480));
  pieces = [];
  const raw = new Uint8Array(audio.buffer);
  let encoded = '';
  for (let i = 0; i < raw.length; i += 24576)
    encoded += btoa(String.fromCharCode(...raw.subarray(i, i + 24576)));
  send('audio', encoded);
  if (!call) releaseMic();
}
function endMic() {
  nextAction = null;
  releaseMic();
  alertUser();
  if (turn) interrupt();
  else if (phase !== 'stopping') state('idle');
}
$('talk').onclick = () => {
  if (turn) interrupt();
  else if (phase === 'listening') submitAudio();
  else if (call) {
    listen();
  } else beginMic(false);
};
$('call').onclick = () => {
  if (call || phase === 'listening') {
    endMic();
    return;
  }
  if (localOnly) return;
  if (turn) interrupt(() => beginMic(true));
  else beginMic(true);
};
$('preview').onclick=async()=>{
  if(phase!=='idle'||call||!online)return;
  try{ await ensureAudio(); }catch { alertUser('Audio output is unavailable.');return; }
  if(phase==='idle'&&!call)send('sample',null);
};
$('text').oninput = refreshInput;
$('ask').onsubmit = async (e) => {
  e.preventDefault();
  const text = $('text').value.trim();
  if (!text || $('send').disabled) return;
  try {
    await ensureAudio();
  } catch {
    alertUser('Audio output is unavailable. Check your browser audio settings.');
    return;
  }
  if (!online || !['idle', 'speaking', 'waiting'].includes(phase)) return;
  $('text').value = '';
  if (turn) interrupt(() => send('text', text));
  else send('text', text);
};
$('reset').onclick = () => {
  releaseMic();
  interrupt(null, true);
};
$('sound').onclick = () => {
  muted = !muted;
  if (volume) volume.gain.value = muted ? 0 : 1;
  $('waves').setAttribute('d', muted ? 'M16 9l6 6m0-6-6 6' : waveIcon);
  $('sound').title = muted ? 'Unmute reply' : 'Mute reply';
  $('sound').setAttribute('aria-label', $('sound').title);
};
$('wide').hidden = !document.fullscreenEnabled;
$('wide').onclick = () =>
  document.fullscreenElement ? document.exitFullscreen() : stage.requestFullscreen();
$('cc').onclick = () => {
  captions = !captions;
  $('cc').setAttribute('aria-pressed', captions);
  if (!captions) subtitle('');
};
document.addEventListener('click', (e) => {
  document.querySelectorAll('details[open]').forEach((d) => {
    if (d.id !== 'tailor' && !d.contains(e.target)) d.open = false;
  });
});
document.addEventListener('keydown', (e) => {
  if(e.target.closest('input,textarea,select,dialog'))return;
  if (e.key === 'Escape') {
    if (document.querySelector('details[open]'))
      document.querySelectorAll('details').forEach((d) => (d.open = false));
    else if (call || phase === 'listening' || phase === 'permission') endMic();
    else if (turn) interrupt();
  }
  if (e.target.tagName === 'INPUT' || e.altKey || e.ctrlKey || e.metaKey || e.repeat) return;
  if (!window.ensemble?.context() && /^[1-4]$/.test(e.key)) choose(+e.key - 1);
});
let leaving = false;
function leavePage() {
  leaving = true;
  document.body.hidden = true;
  releaseMic();
  clearPlayback();
  socket?.close();
}
window.addEventListener('pagehide', leavePage);
window.addEventListener('pageshow', e => {
  if (e.persisted) location.reload();
});
let visibilityEpoch = 0;
document.addEventListener('visibilitychange', async () => {
  const epoch = ++visibilityEpoch;
  document.body.hidden = true;
  if (document.hidden) {
    if (call || mic || turn || phase === 'permission') {
      endMic();
      alertUser('Playback and recording stopped when you left this tab.');
    }
    return;
  }
  // A browser can switch accounts while this tab is in the background.
  // Keep its former contents covered until the server confirms this scope.
  try {
    const response = await fetch(studioPath('/who'), { cache: 'no-store', redirect: 'error' });
    if (!response.ok || !(await response.json()).ok) throw Error('Session changed');
    if (epoch !== visibilityEpoch || leaving) return;
    if (loaded && !demoMode) await window.gallery.review(true);
    if (epoch === visibilityEpoch && !leaving) document.body.hidden = false;
  } catch {
    if (epoch !== visibilityEpoch || leaving) return;
    leavePage();
    location.replace(demoMode ? '/demo/' : '/');
  }
});
function configureDemo() {
  const button = $('demoMode');
  button.hidden = false;
  if (!demoMode) {
    button.onclick = () => {
      if (call || mic || turn || phase === 'permission') endMic();
      window.open('/demo/', '_blank', 'noopener,noreferrer');
    };
    return;
  }
  document.documentElement.classList.add('demo');
  document.title = 'Avatar · Demo';
  button.textContent = 'Exit demo';
  button.title = 'Return to your studio';
  button.onclick = () => {
    leavePage();
    window.close();
    setTimeout(() => location.replace('/'), 100);
  };
  $('identity').textContent = 'Demo';
  $('demoBanner').hidden = false;
  for (const id of ['spend','journal','preferences','photosTab','appearances','tailor','backLive','weatherDialog','privacy']) $(id).hidden = true;
  document.querySelector('footer div').textContent = 'Local demo · Recorded sample voice';
  document.querySelector('.example').textContent = 'Tap Preview to hear Avatar in the selected outfit.';
  $('skyChoice').querySelector('[value=live]').remove();
  $('wx').disabled = true;
  $('wx').title = 'Simulated weather';
  $('text').placeholder = 'Try a demo command…';
}
configureDemo();
if (localOnly) {
  $('text').placeholder = 'Type a local command…';
  $('text').setAttribute('aria-label', 'Type a local command');
  $('tailor').hidden = $('describeLook').hidden = true;
  document.querySelector('#newLookPanel p:not([id])').textContent = 'Upload a portrait or use a photo from your library.';
  document.querySelector('.example').textContent = 'Try “Use the astronaut suit and keep it local.”';
  // Preserve the label that My avatars updates when a saved voice changes.
  const savedVoice = $('voiceLabel');
  savedVoice.parentElement.replaceChildren('Saved voice · ', savedVoice, ' · Preview uses the configured recording');
  const audioHelp = $('privacy').querySelectorAll('p');
  audioHelp[0].textContent = 'Talk records one command. Choose Send for local speech recognition or Cancel to discard it.';
  audioHelp[1].textContent = 'Live conversation is off for this account. Preview uses a saved recording. Your microphone audio stays on the local system.';
}
document.body.hidden = document.hidden;
state('connecting');
