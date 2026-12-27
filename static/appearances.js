/* Conversation and menu share one proposal. Only a fresh answer for the exact
   displayed proposal can submit it. Never restore a paid approval from disk. */
window.makeover=(()=>{
  'use strict';
  const original={id:'avatar',character:'avatar',status:'ready',name:'Avatar · Original',rest:'/back.jpg'};
  let faces=[],active='avatar',proposal=null,queued='',last=null,posting=false,expiry=0,portraitEpoch=0;
  const pending=p=>['preparing','waiting','fitting'].includes(p.status);
  const ready=()=>[original,...faces.filter(f=>f.status==='ready'&&f.character==='avatar')];
  const lookup=id=>ready().find(f=>f.id===id);
  const dismissed=new Set();
  let revision=0;
  const types={outfit:'outfit',appearance:'appearance',scene:'scene'};
  function status(text,record=false){
    $('designNote').textContent=text;$('designNote').hidden=!text;
    $('designResult').textContent=text;
    if(text&&record)logMessage('Studio',text,'note');
  }
  function run(fn){
    return Promise.resolve().then(fn).catch(e=>{
      status(e instanceof TypeError?'Connection lost. Check Photos and usage before retrying.':e.message,true);
    });
  }
  function clear(){
    wardrobeProgress('');
    $('approve').hidden=false;
    ++portraitEpoch; ++revision;
    clearTimeout(expiry);proposal=null;
    $('proposal').hidden=true;$('proposalImage').removeAttribute('src');$('rights').checked=false;
  }
  let engines=[],chosen='';
  const engine=id=>engines.find(entry=>entry.id===id);
  const enabled=e=>e&&(e.available||e.id==='worker');
  const freshCode=()=>20+crypto.getRandomValues(new Uint8Array(1))[0]%80;
  function populate(node,id){
    node.replaceChildren(...engines.map(e=>{
      const label=e.label+(e.available?'':e.id==='worker'?' · offline, queue only':e.configured===false?' · not configured':' · unavailable');
      const o=new Option(label,e.id);o.disabled=!enabled(e);return o;
    }));
    node.value=id;
  }
  function backends(items,defaultId){
    if(!items.length)return;
    const prior=engine(proposal?.backend);
    engines=items;
    if(!chosen){
      try{chosen=studioPrefs.getItem('avatar.compute')||''}catch{}
      if(!engine(chosen)||chosen==='modal')chosen=defaultId;
    }
    populate($('compute'),chosen);
    $('computeNote').textContent=(engine(chosen)?.message||'Unavailable')+' Live speech playback stays on this device.';
    if(proposal?.kind==='fit'){
      const e=engine(proposal.backend);
      if(!e||e.available!==prior?.available||e.budget_usd!==prior?.budget_usd){
        clear();status('Compute availability changed. Review the portrait again.');
      }
    }
  }
  function selectBackend(id){
    if(!enabled(engine(id)))throw Error(engine(id)?.message||'Compute unavailable. No change made.');
    chosen=id;
    if(id!=='modal')try{studioPrefs.setItem('avatar.compute',id)}catch{}
    $('compute').value=id;
    $('computeNote').textContent=engine(id).message+' Live speech playback stays on this device.';
    if(proposal?.kind==='fit')show({...proposal,backend:id,loaded:false,label:$('portraitName').value});
  }
  function show(item){
    clear();
    const p=item.photo,compute=engine(item.backend);
    const small=item.retry?.small_face;
    proposal=item;
    $('fitComputeLabel').hidden=$('portraitLabel').hidden=$('proposalImage').hidden=false;
    $('proposalDescription').textContent=small?
      'After permission, the studio will check the original at full resolution and use a local close-up to prepare expressions. The full photo stays available. Facial detail may look softer. A closer portrait gives clearer expressions.':
      item.crop?'':p.framing==='full-body'?'Check the whole outfit and both feet. Only the face will move during speech.':
      'For one person, we keep the whole photo and animate the face. For two, choose Use two speakers.';
    $('rightsLine').hidden=item.generated;
    $('editDraft').hidden=true;
    $('pairPhoto').hidden=!!(item.crop||small);
    $('approve').disabled=true;
    $('proposal').hidden=false;
    {
      populate($('fitCompute'),item.backend);
      const paid=item.backend==='modal';
      if(paid)item.code=freshCode();
      $('proposalTitle').textContent=small?'Retry with the original photo':item.character==='guest'?'Preview guest':'Preview appearance';
      $('terms').textContent=(compute?.message||'Compute unavailable.')+' '+(paid?
        'Send derived, identifiable facial data to Modal for one paid GPU job. Reserve $'+compute?.budget_usd+' from the configured budget. This estimate is separate from model API charges. Cancelling may still incur costs.':
        'Expression rendering can take several minutes. Your current face stays active.');
      $('approve').textContent=paid?'Approve paid Modal fit':small?'Approve & retry':'Approve & prepare';
      $('phrase').textContent=enabled(compute)?'Say or type “'+(item.generated?'Please approve ':'I have permission, approve ')+(paid?'paid Modal fitting '+item.code:compute.label+' fitting')+'”':'Select an available backend.';
      $('portraitName').value=item.retry?.name||item.label||p.name.replace(/^Avatar appearance · /i,'').slice(0,48);
      $('portraitName').readOnly=!!item.retry;
      $('proposalImage').src=studioPath(p.url);
      $('proposalImage').decode().then(()=>{
        if(proposal===item){item.loaded=!!enabled(compute);$('approve').disabled=!item.loaded||(!item.generated&&!$('rights').checked)}
      }).catch(()=>{if(proposal===item){clear();status('Could not display the original. Reopen it in Photos.')}});
    }
    expiry=setTimeout(()=>{
      if(item===proposal){clear();status('This approval expired. Reopen the photo or review the design again.')}
    },5*60*1000);
    $('proposal').scrollIntoView({block:'nearest',behavior:'smooth'});
  }
  function draft(type,description){
    if(posting||!Object.hasOwn(types,type)||!description?.trim())return false;
    if(!send('text',description.trim(),type)){
      status('Wait for the current reply to finish, then review the design.');
      return false;
    }
    return true;
  }
  function edit(type,description=''){
    clear();panel('ward');
    $('designKind').value=type;$('designKind').onchange();$('designText').value=description;
    $('tailor').open=true;$('tailor').scrollIntoView({block:'nearest'});$('designText').focus();
  }
  async function preview(photo,retry=null,character='avatar',crop=''){
    if(!photo||!['photo','portrait'].includes(photo.type))throw Error('Choose a portrait or photo in Photos first.');
    if(posting)return;
    const existing=faces.find(f=>f.photo_id===photo.id && (character==='avatar'?f.character==='avatar':f.character===f.id));
    if(existing?.status==='ready'){clear();status('Already prepared. Choose '+existing.name+' in Appearance.');return}
    if(existing&&pending(existing)){status('Already being prepared.');return}
    clear();
    const prior=retry||existing;
    if(prior?.insufficient_detail){
      // Keep a failed full-resolution check from offering an identical fit.
      dismissed.delete(prior.id);lastJobs='';
      refresh(faces,active,lastOffline);status('');
      $('jobs').scrollIntoView({block:'nearest'});
      return;
    }
    const serial=++portraitEpoch;
    let generated=false;
    try{generated=(await gallery.request('/portrait-origin/'+photo.id)).generated===true}catch{}
    if(serial!==portraitEpoch)return;
    show({kind:'fit',character,backend:prior?.backend||chosen,photo,generated,retry:prior,loaded:false,crop,label:crop});
  }
  let noticeTimer,secondsTimer,started,stopTracking;
  function prepareNotice(box){
    const title=document.createElement('strong'),time=document.createElement('time');
    const dismiss=document.createElement('button');
    time.setAttribute('aria-hidden','true');
    dismiss.type='button';dismiss.textContent='×';
    dismiss.setAttribute('aria-label','Dismiss design status');
    dismiss.onclick=()=>wardrobeProgress('');
    box.prepend(title,time);box.append(dismiss);
    // Keep the same live region visible even when a tall video or open
    // wardrobe scrolls the conversation controls out of view.
    if(window.IntersectionObserver){
      const slot=document.createElement('div'),anchor=document.createElement('i');
      slot.className='designDock';
      box.before(slot);slot.append(anchor,box);
      new IntersectionObserver(([entry])=>{
        slot.classList.toggle('floating',!entry.isIntersecting);
      },{rootMargin:'-38px 0px'}).observe(anchor);
    }
  }
  function wardrobeProgress(message,done=false,state=done?'saved':'busy',label='Working'){
    const box=$('wardrobeProgress');
    if(!box)return;
    clearTimeout(noticeTimer);
    if(state!=='busy'||!message){
      clearInterval(secondsTimer);secondsTimer=null;stopTracking?.();
    }
    const text=box.querySelector('span');
    box.hidden=!message;
    if(!message){
      text.textContent='';
      return;
    }
    if(!box.querySelector('strong'))prepareNotice(box);
    const title=box.querySelector('strong'),time=box.querySelector('time');
    const heading={waiting:'Waiting for your reply',saved:'Done',error:'Change stopped'}[state]||label;
    box.dataset.state=state;
    time.hidden=box.querySelector('progress').hidden=state!=='busy';
    box.querySelector('button').hidden=state!=='error'&&state!=='saved';
    if(title.textContent!==heading)title.textContent=heading;
    if(text.textContent!==message)text.textContent=message;
    if(state==='busy'&&!secondsTimer){
      started=performance.now();
      const tick=()=>{time.textContent=Math.floor((performance.now()-started)/1000)+'s'};
      tick();secondsTimer=setInterval(tick,1000);
    }
    if(state==='saved')noticeTimer=setTimeout(()=>wardrobeProgress(''),5500);
  }
  function wardrobeError(message){wardrobeProgress(message,true,'error')}
  function voiceDisconnected(){
    // Voice and image editing use separate connections. Discard unconfirmed
    // proposals, but keep a submitted HTTP edit and its receipt visible.
    const box=$('wardrobeProgress');
    queued='';
    if(!proposal&&box&&!box.hidden&&['busy','saved','error'].includes(box.dataset.state))return;
    clear();
    window.studio?.cancelChanges?.();
  }
  function trackDesign(order,current,description){
    if(!order.confirm||!/^[a-f0-9]{32}$/.test(order.intent))return ()=>{};
    const stages={
      waiting:['Waiting for the studio','Your design request was sent.'],
      preparing:['Preparing','Checking the design and preparing the image…'],
      generating:[order.garment==='photo'?'Editing photo':'Generating image',description],
      applying:['Applying design',order.garment==='photo'?'Fitting the edit to the original photo…':'Preparing the new image for Photos…'],
      saved:['Image saved','Loading the saved image…']
    };
    let timer,controller;
    const stop=()=>{
      if(stopTracking===stop)stopTracking=null;
      clearTimeout(timer);controller?.abort();
    };
    const active=()=>current()&&stopTracking===stop;
    async function poll(){
      if(!active())return;
      controller=new AbortController();
      const limit=setTimeout(()=>controller.abort(),5000);
      try{
        const {stage,elapsed}=await gallery.request('/design/progress/'+order.intent,{signal:controller.signal});
        if(!active())return;
        if(stage==='failed'){wardrobeError('The design failed. Check Photos and usage before retrying.');return}
        if(stage==='waiting'&&performance.now()-started>=10000){
          wardrobeProgress('The studio hasn’t confirmed this request yet. Check Photos and usage before retrying.',false,'busy','Status delayed');
          return;
        }
        const [title,message]=stages[stage]||stages.waiting;
        if(Number.isFinite(elapsed))started=Math.min(started,performance.now()-elapsed*1000);
        wardrobeProgress(message,false,'busy',title);
      }catch{
        if(active())wardrobeProgress('Waiting for an update. Your request hasn’t been resubmitted.',false,'busy','Status delayed');
      }finally{clearTimeout(limit)}
      if(active())timer=setTimeout(poll,2000);
    }
    stopTracking=stop;
    timer=setTimeout(poll,2000);
    return stop;
  }
  function recipient(m){
    const scene=window.ensemble?.context();
    if(!scene&&m.slot==null)return null;
    const picked=window.ensemble?.outfitTarget(m.slot);
    if(!picked||picked.name!==m.target)throw Error('The person on screen changed. Please ask again.');
    return picked;
  }
  function checkAnchor(anchor,target){
    if(!target?.pair||!anchor||anchor.id!==target.pair.id||anchor.revision!==target.pairRevision||
       anchor.photo!==target.photoId||anchor.slot!==target.slot||!ensemble.outfitCurrent(target))
      throw Error('The photo or wearer changed. Ask me again with the right couple on screen.');
  }
  function review(m){
    clear();status('');
    const target=m.kind==='outfit'&&m.action!=='which'?recipient(m):null;
    if(m.photoEdit)checkAnchor(m.anchor,target);
    const which=m.action==='which';
    const item=proposal={kind:m.action,type:m.kind,review:m.review,target,
      photoEdit:!!m.photoEdit,description:m.description,wearer:m.target,readback:m.turn,heard:false,spoken:m.spoken};
    $('proposalTitle').textContent=which?'Who should wear it?':m.target?'Outfit for '+m.target:'New '+m.kind;
    $('proposalDescription').textContent=which?m.note:m.description;
    $('terms').textContent=which?'':m.photoEdit?'One paid edit sends the full photo to OpenAI. Your original stays saved.':('One paid OpenAI image · '+(m.flat?'Clothing description only. No photo sent.':
      m.kind==='outfit'?'Uses the original studio template.':'Description only.')+' Cost tracked after generation.');
    $('phrase').textContent=which?'Say or type a name, or say “cancel”.':'Say yes, no, or tell me what to change.';
    for(const id of ['portraitLabel','fitComputeLabel','proposalImage','rightsLine','pairPhoto','editDraft','approve'])$(id).hidden=true;
    $('proposal').hidden=false;
    wardrobeProgress(which?'Who should wear it?':'Say yes, no, or tell me what to change. Nothing has started yet.',false,'waiting');
    $('proposal').scrollIntoView({block:'nearest'});
    expiry=setTimeout(()=>{
      if(proposal===item){
        clear();
        const note='Design review expired. Ask again to continue.';
        status(note);wardrobeError(note);
      }
    },150000);
  }
  function heard(id,played){
    if(proposal?.readback===id&&(!proposal.spoken||played))proposal.heard=true;
  }
  async function fulfill(m,snapshot){
    const paid=m.action==='order';
    if(paid&&(!snapshot||proposal!==snapshot||!snapshot.heard||snapshot.kind!=='review'||
        snapshot.review!==m.review||m.order.kind!==snapshot.type||m.order.description!==snapshot.description)){
      throw Error('The design changed. Please review it again.');
    }
    const kind=paid?m.order.kind:'outfit';
    const target=paid?snapshot.target:recipient(m);
    const photoEdit=paid?m.order.garment==='photo':m.method==='photo';
    if(paid&&photoEdit!==snapshot.photoEdit)throw Error('The editing method changed. Please ask again.');
    if(photoEdit)checkAnchor(paid?m.order.anchor:m.anchor,target);
    const name=target?.name||m.target||snapshot?.wearer||'the current avatar';
    const paired=window.ensemble?.context();
    if(kind==='outfit'&&((target&&!ensemble.outfitCurrent(target))||(!target&&paired)))
      throw Error('The wearer changed. Please ask again.');
    clear();status('');
    const version=revision;
    const current=()=>revision===version;
    const progress=message=>{if(current())wardrobeProgress(message)};
    const post=(url,body)=>gallery.request(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    let p=null,receipt='';
    try{
      if(paid){
        const description=photoEdit?'Editing '+name+'’s clothes in the photo…':kind==='outfit'?'Creating an outfit for '+name+'…':'Creating one '+kind+'…';
        wardrobeProgress(description,false,'busy','Submitting design');
        const stop=trackDesign(m.order,current,description);
        const result=await post('/design',m.order).finally(stop);
        p=result.photo;
        receipt=result.usd==null?'Cost unconfirmed':'est. $'+result.usd.toFixed(4);
        logMessage('Studio','Saved to Photos · '+receipt,'note');
      }else if(m.method==='tee'){
        progress('Preparing a black tee for '+name+'…');
        p=(await post('/garment/tee',{color:'black'})).photo;
      }else if(m.method==='saved'||photoEdit){
        progress('Loading the outfit for '+name+'…');
        p=gallery.find(m.photo);
        if(!p)throw Error('That saved outfit is unavailable. Refresh your library.');
      }else if(m.method!=='restore'||!target)throw Error('Choose a person first.');
      if(p)gallery.photoUpdated(p);
      if(!current())return;
      let note;
      if(target){
        const result=await (photoEdit?ensemble.applyPhoto:ensemble.applyOutfit)(target,p,{current,progress});
        note=name+'’s outfit '+(p?'changed':'restored')+(result.saved?' and saved.':'.');
      }else if(kind==='appearance'){
        wardrobeProgress('');
        await preview(p);
        return;
      }else if(paired){
        note='Scene saved. Return to the studio to use it.';
      }else{
        progress(kind==='scene'?'Loading the new scene…':'Fitting the outfit on '+name+'…');
        if(!await studio.usePhoto(p))throw Error('The selection changed. Choose the saved design again.');
        note=kind==='scene'?'Scene changed.':name+'’s outfit changed.';
      }
      if(current()){
        if(!paid)note+=' No image charge.';
        if(receipt)note+=' · '+receipt;
        logMessage('Studio',note,'note');
        wardrobeProgress(note,true);
      }
    }catch(e){
      const error=(e instanceof TypeError?'Connection lost.':e.message)+(paid?' Check Photos and usage before retrying.':'');
      if(current()){wardrobeError(error);logMessage('Studio',error,'note')}
      else if(paid)logMessage('Studio',error,'note');
    }
  }
  function openPair(photo){
    if(!photo||!window.ensemble?.open(photo,true))throw Error('Open the original in Photos and choose Full body.');
    clear();status('');
    for(const f of faces)if(f.face_error&&f.photo_id===photo.id)dismissed.add(f.id);
    refresh(faces,active,false);
  }
  async function fit(item,name){
    const photo=item.photo;
    if(item.retry?.small_face)status('Checking the original photo locally…');
    // Consent is required before this local check. Never submit a group image
    // to a single-face worker or spend a previous approval on a new crop.
    const result=await gallery.request('/body/detect',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({photo:photo.id,confirm:true})});
    if(item.revision!==revision)return;
    const count=result.boxes.length;
    if(count===2&&!item.crop){openPair(photo);return}
    if(count!==1)throw Error(count===0?
      'No face was detected. Try a clearer front view, or use Full body to place the boxes manually.':
      'Choose a photo of one or two people with separate, unobstructed faces.');
    const options={method:'POST',headers:{'X-Avatar-Consent':'yes'}};
    let path;
    if(resolveBackend(item).id==='modal'){
      options.headers['X-Modal-Consent']='yes';
      options.headers['X-Modal-Budget-USD']=resolveBackend(item).budget_usd;
    }
    if(item.retry)path='/profiles/'+item.retry.id+'/retry?backend='+encodeURIComponent(item.backend);
    else{
      const response=await fetch(studioPath(photo.url));
      if(!response.ok)throw Error('The original is unavailable. Reopen the portrait in Photos.');
      options.body=await response.blob();
      if(item.revision!==revision)return;
      path='/profiles?'+new URLSearchParams({name,character:item.character,photo_id:photo.id,backend:item.backend});
    }
    const f=await gallery.request(path,options);
    dismissed.delete(f.id);
    status('');
    logMessage('Studio',f.name+' · '+f.message,'note');
    await gallery.refreshFaces();
  }
  function resolveBackend(item){
    const selected=engine(item.backend);
    if(!enabled(selected))throw Error('The selected backend is unavailable.');
    return selected;
  }
  async function submit(item,spoken=false){
    if(item?.kind!=='fit'||posting||proposal!==item)throw Error('That approval is no longer current. Review the latest proposal.');
    const name=$('portraitName').value.trim();
    if(item.kind==='fit'){
      if(!name)throw Error('Give this look a name.');
      const e=resolveBackend(item);
      if(e.id==='modal'&&!spoken&&!confirm('Send facial data to Modal and reserve $'+e.budget_usd+' for one GPU job? Costs can continue after cancellation.'))return;
      if(!item.loaded||(!spoken&&!item.generated&&!$('rights').checked))throw Error('Review the portrait and confirm permission first.');
    }
    clear();item.revision=revision;posting=true;$('designGo').disabled=true;$('uploadLook').disabled=true;
    try {
      await fit(item,name);
    }catch(e){
      if(item.revision!==revision){logMessage('Studio','Earlier request ended. Check Photos and costs before retrying.','note');return}
      if(item.kind==='fit')show({...item,loaded:false});
      throw e;
    }finally{posting=false;$('designGo').disabled=false;$('uploadLook').disabled=false}
  }
  function queue(id){
    if(!lookup(id))return false;
    queued=id;
    if(!turn)afterTurn();
    return true;
  }
  function afterTurn(){
    if(!queued)return;
    const f=lookup(queued);queued='';
    if(f)run(()=>gallery.activate(f));
  }
  function localDraft(text){
    clear(); last=null;$('designText').value='';$('tailor').open=false;
    studio.cancelChanges();
    const normalized=s=>' '+s.toLowerCase().replace(/[^a-z0-9]+/g,' ').trim()+' ';
    const query=normalized(text);
    const presets=[
      ['everyday','knit sweater','sweater'],['strategist','blazer'],
      ['astronaut','flight suit','space suit','spacesuit','pilot'],['cartographer','cloak']
    ];
    const choices=presets.map((aliases,index)=>({index,name:looks[index][1]+' · '+looks[index][2],aliases}));
    for(const photo of gallery.looksForStudio().filter(p=>p.type==='outfit')){
      const title=photo.name.replace(/^Avatar outfit · /i,'');
      choices.push({photo,name:title,aliases:[title]});
    }
    const matches=choices.map(o=>({...o,score:Math.max(...o.aliases.map(a=>query.includes(normalized(a))?a.length:0))}))
      .filter(o=>o.score).sort((a,b)=>b.score-a.score);
    const choice=matches.length&&matches[0].score!==matches[1]?.score?matches[0]:null;
    proposal={kind:'local',choice};
    $('proposal').hidden=false;
    $('proposalTitle').textContent='Local outfit · Review';
    $('proposalDescription').textContent=choice?.name||'Name one saved outfit or choose Everyday, Strategist, Astronaut or Cartographer.';
    $('terms').textContent='Saved clothing only. No cloud request or image charge. Numeric seeds are unavailable.';
    $('fitComputeLabel').hidden=$('proposalImage').hidden=$('portraitLabel').hidden=$('rightsLine').hidden=$('editDraft').hidden=true;
    $('approve').disabled=!choice;
    $('approve').textContent='Approve local outfit';
    $('phrase').textContent=choice?'Say or type “Approve local outfit”':'Say the outfit name or “Cancel draft”.';
    wardrobeProgress($('phrase').textContent,false,'waiting');
    status('');$('proposal').scrollIntoView({block:'nearest'});
    expiry=setTimeout(()=>{clear();status('Local review expired.')},5*60*1000);
  }
  async function applyLocal(item){
    if(item!==proposal||!item?.choice)throw Error('Review a local outfit first.');
    const choice=item.choice;clear();
    const version=revision;
    wardrobeProgress('Loading '+choice.name+'…');
    try{
      if(choice.photo){
        if(!await studio.usePhoto(choice.photo))throw Error('Could not apply that outfit. Check the active avatar.');
      }else choose(choice.index);
      if(version!==revision)return;
      const note='Using '+choice.name+' · local only';
      wardrobeProgress(note,true);logMessage('Studio',note,'note');
    }catch(e){
      if(version===revision){wardrobeError(e.message);logMessage('Studio',e.message,'note')}
    }
  }
  function control(m,snapshot){
    // Record the proposal before a text-only turn can finish.
    if(m.action==='review'||m.action==='which'){try{review(m)}catch(e){wardrobeError(e.message);logMessage('Studio',e.message,'note')}return}
    run(async()=>{
      if(['fit','discard','local_apply'].includes(m.action)&&(!snapshot||proposal!==snapshot))
        throw Error('The proposal changed. Please review the latest version.');
      switch(m.action){
        case 'camera':window.studio.setCamera(m.framing);break;
        case 'dress':case 'order':
          try{await fulfill(m,snapshot)}catch(e){
            if(m.action==='dress'||(snapshot&&snapshot===proposal))wardrobeError(e.message);
            logMessage('Studio',e.message,'note');
          }
          break;
        case 'dismiss':clear();status(m.note);break;
        case 'info':if(snapshot?.review&&proposal===snapshot)clear();status(m.note);break;
        case 'local_draft':localDraft(m.description);break;
        case 'local_apply':await applyLocal(snapshot);break;
        case 'compute':selectBackend(m.backend);status(engine(m.backend).label+' selected for expression rendering.');break;
        case 'draft':if(!draft(m.kind,m.description))status('Finish the current design first.');break;
        case 'fit':await submit(snapshot,true);break;
        case 'discard':clear();status(m.note);break;
        case 'preview':await preview(gallery.current());break;
        case 'original':queue('avatar');break;
        case 'latest':{
          const newest=faces.find(f=>f.character==='avatar'&&!['cancelled','error'].includes(f.status));
          if(!newest||!queue(newest.id))status('The latest appearance is not ready yet.');break;
        }
        case 'stopFit':{
          const job=faces.find(pending);
          if(job)await cancel(job);else status('No active fitting job.');break;
        }
        case 'variation':
          if(last&&!posting)draft(last.type,last.description);
          else status('Describe a new outfit, scene or appearance first.');
          break;
        default:status(m.note);
      }
    });
  }
  async function cancel(f){
    await gallery.request('/profiles/'+f.id+'/cancel',{method:'POST'});
    await gallery.refreshFaces();
    status('Cancelled '+f.name+'. Any late result will be discarded.',true);
  }
  function button(text,fn,primary=false){
    const b=document.createElement('button');b.type='button';b.textContent=text;
    if(primary)b.className='primary';
    b.onclick=()=>{b.disabled=true;run(fn).finally(()=>b.disabled=false)};
    return b;
  }
  function card(f,offline,images){
    const card=document.createElement('article');card.className='projectCard';
    const info=document.createElement('div');info.className='jobInfo';
    const title=document.createElement('h2'),note=document.createElement('p');
    if(f.small_face)card.classList.add('faceRecovery');
    const state=f.small_face?(f.insufficient_detail?'Closer portrait needed':'Retry at full resolution'):f.status;
    title.textContent=f.name+' · '+(pending(f)?f.progress+'%':state);
    note.textContent=offline?'Checking connection…':(engine(f.backend)?.label||'Worker')+' · '+f.message+
      (f.detail_limited?' Facial details may look softer at this size.':'');
    info.append(title,note);
    const actions=document.createElement('div');actions.className='actions';
    if(pending(f)){
      const progress=document.createElement('progress');progress.max=100;progress.value=f.progress;
      progress.setAttribute('aria-label','Expression preparation');info.append(progress);
      actions.append(button('Cancel fit',()=>cancel(f)));
    }else{
      if(f.face_error&&f.photo_id)actions.append(button('Use two speakers',()=>openPair(gallery.find(f.photo_id)),true));
      if(f.status==='ready')actions.append(button(f.full_body?'Use full body':'Use look',()=>gallery.activate(f,false,null,f.full_body?'full':null),true));
      else if(f.can_retry&&f.photo_id&&!f.insufficient_detail)actions.append(button('Review & retry',async()=>{
        const photo=gallery.find(f.photo_id);
        await preview(photo,f,f.character==='avatar'?'avatar':'guest');
      },true));
      if(f.small_face&&f.photo_id){
        actions.append(button('Upload closer portrait',()=>choosePortrait(f),f.insufficient_detail));
        if(f.insufficient_detail)actions.append(button('Use a prepared face',()=>{
          const photo=gallery.find(f.photo_id);
          if(!photo||!window.ensemble?.open(photo))throw Error('Choose the original in Photos and open Full body.');
          status('Check the face placement and choose a prepared face for this person.');
        }));
      }
      actions.append(button('Dismiss',()=>{dismissed.add(f.id);gallery.forgetImages(card);card.remove()}));
    }
    if(f.status==='ready'||f.photo_id){
      const img=images.get(f.id)||document.createElement('img');
      images.delete(f.id);img.alt='';img.dataset.job=f.id;
      img.classList.toggle('wholeThumb',!!f.full_body);
      gallery.deferImage(img,f.rest||'/library/'+f.photo_id+'/image');
      card.append(img);
    }
    card.append(info,actions);return card;
  }
  let lastList='',lastJobs='',recentReady='';
  let pairedPhotos=new Set(),lastOffline=false;
  function savedCouples(rows){
    window.personas?.savedCouples?.(rows);
    // A failed single-person fit stays in Photos for review. Once the photo
    // has a working pair it no longer needs a recovery banner on every visit.
    pairedPhotos=new Set(rows.filter(row=>row.available&&row.scene).map(row=>row.scene.photo));
    refresh(faces,active,lastOffline);
  }
  function refresh(list,id,offline){
    lastOffline=offline;
    const completed=list.find(f=>f.status==='ready'&&faces.some(old=>old.id===f.id&&pending(old)));
    if(completed){
      recentReady=completed.id;
      logMessage('Studio',completed.name+' is ready. Choose '+(completed.full_body?'Use full body':'Use look')+' or ask for the new look.','note');
    }
    faces=list;active=id;
    const choices=ready(),key=JSON.stringify(choices.map(p=>[p.id,p.name]))+id;
    if(key!==lastList){
      const guest=list.find(p=>p.id===id&&p.character!=='avatar');
      if(guest)choices.push(guest);
      $('facePicker').replaceChildren(...choices.map(p=>new Option(p.name+(p.full_body?' · Full body':'')+(p.shared?' · Shared':''),p.id)));
      $('facePicker').value=id;
      lastList=key;
    }
    const jobs=faces.filter(f=>pending(f)||(!dismissed.has(f.id)&&!(f.face_error&&pairedPhotos.has(f.photo_id))&&(
      (f.id===recentReady&&active!==f.id)||(f.status!=='ready'&&f.photo_id))));
    const summary=JSON.stringify(jobs)+offline;
    if(summary!==lastJobs){
      const images=new Map([...$('jobs').querySelectorAll('img')].map(img=>[img.dataset.job,img]));
      const cards=jobs.map(f=>card(f,offline,images));
      gallery.forgetImages($('jobs'));
      $('jobs').replaceChildren(...cards);
      lastJobs=summary;
    }
  }
  function choosePortrait(previous){
    if(posting)return;
    const input=$('lookFile');
    input.onchange=()=>run(async()=>{
      const file=input.files[0];input.value='';
      if(!file||posting)return;
      if(file.size>12*1024**2)throw Error('Use a photo up to 12 MiB.');
      clear();status('Saving the portrait privately…');
      const version=revision;
      const p=await gallery.request('/library?'+new URLSearchParams({name:'Private portrait',type:'portrait'}),{method:'POST',body:file});
      if(version!==revision){gallery.photoUpdated(p);return}
      gallery.openPhoto(p);status('');logMessage('Studio','Portrait saved privately. Review it before preparing facial expressions.','note');
      // A closer portrait is a new source. Never carry over permission, a
      // previous job id or payment approval from the old review.
      await preview(p,null,previous&&previous.character!=='avatar'?'guest':'avatar');
    });
    input.click();
  }
  function init(){
    for(const id of ['compute','fitCompute'])$(id).onchange=()=>run(()=>selectBackend($(id).value));
    $('newLook').onclick=()=>{
      $('newLookPanel').hidden=!$('newLookPanel').hidden;
      $('newLook').setAttribute('aria-expanded',String(!$('newLookPanel').hidden));
    };
    $('describeLook').onclick=()=>edit('appearance');
    $('uploadLook').onclick=()=>choosePortrait();
    $('facePicker').onchange=()=>run(async()=>{
      const f=lookup($('facePicker').value);$('facePicker').value=active;
      if(f)await gallery.activate(f);
    });
    $('designKind').onchange=()=>{$('designText').placeholder={appearance:'An adult with short copper curls, hazel eyes and freckles…',scene:'A pine forest beside a mountain lake at sunrise…',outfit:'A midnight silk jacket with silver embroidery…'}[$('designKind').value]};
    $('designGo').onclick=()=>{
      const text=$('designText').value.trim();
      if(!text){$('designText').focus();return}
      draft($('designKind').value,text);
    };
    for(const id of ['designKind','designText'])$(id).addEventListener('input',()=>{if(proposal?.review)clear()});
    $('editDraft').onclick=()=>edit(proposal.type,proposal.description);
    $('pairPhoto').onclick=()=>run(()=>{
      if(!posting&&proposal?.kind==='fit')openPair(proposal.photo);
    });
    $('discard').onclick=()=>{clear();status('Proposal dismissed.')};
    $('rights').onchange=()=>{$('approve').disabled=!proposal?.loaded||!$('rights').checked};
    $('approve').onclick=()=>{const current=proposal;run(()=>current?.kind==='local'?applyLocal(current):submit(current))};
    $('reset').addEventListener('click',()=>{clear();last=null;queued='';status('')});
  }
  async function restore(){
    let id;
    try{id=studioPrefs.getItem('avatar.lastAppearance')}catch{}
    const saved=lookup(id);
    return saved&&id!=='avatar'&&gallery.activate(saved,true);
  }
  function revoke(id){
    if(queued===id)queued='';
    if([proposal?.photo?.id,proposal?.choice?.photo?.id,proposal?.retry?.id].includes(id))clear();
  }
  return {init,backends,clear,draft,heard,wardrobeProgress,wardrobeError,voiceDisconnected,revoke,preview,refresh,savedCouples,restore,queue,control,afterTurn,clearQueue:()=>{queued='';++revision;wardrobeProgress('');window.studio?.cancelChanges?.()},proposal:()=>proposal?.kind==='fit'&&!proposal.loaded?null:proposal};
})();
