/* Personal photo library. Raw uploads stay on this device. Analysis and fitting
   each have a separate destination and a separate user choice. */
(() => {
  'use strict';
  const types = {photo:'Photo', portrait:'Portrait', scene:'Scene', outfit:'Outfit'};
  const paths = {
    add:'M12 5v14M5 12h14', folder:'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z',
    search:'M17 17l4 4M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z',
    photo:'M2 6a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2ZM2 16l6-6 6 6 3-3 5 5M17 9h.01',
    arrow:'M7 17 18 6M7 6h11v11', edit:'m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1Z M14 6l4 4',
    close:'M5 5l14 14M19 5 5 19',
    star:'m11 4 2.4 7 6.6 2-6.6 2-2.4 7-2.4-7L2 13l6.6-2ZM19 2v6M16 5h6'
  };
  const gs = () => window.studio;
  const ui = {};
  const photos = new Map(), faces = new Map(), links = new Map(), drafts = new Map(), analyzing = new Set();
  const originals = {id:'avatar',name:'Avatar'};
  let root, selected = '', active = 'avatar', polling, offline = false, fitting = false;
  let ready, reviewing, worker = false, visible = 24;
  const pending = p => p && ['preparing','waiting','fitting'].includes(p.status);
  const profileOf = id => faces.get(links.get(id));
  const photoUrl = id => '/library/' + id + '/image';
  const safeId = id => typeof id==='string' && /^[a-f0-9]{32}$/.test(id);
  const current = () => photos.get(selected);
  const label = p => p.name + (p.shared?' · Shared':'');
  let photoRevision=0,faceRevision=0;
  const excluded = new Set();
  const mode = () => gs().settings()?.vision || 'manual';
  const automatic = () => mode() !== 'manual' && gs().settings()?.auto === true;
  const fitFor = id => profileOf(id)?.status || 'ready';
  const context = () => ({photo:selected, fit:fitFor(selected)});
  function el(tag,cls,text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function group(...kids) {
    const n=el('div','ph-row'); n.append(...kids); return n;
  }
  function lineIcon(kind) {
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('aria-hidden','true');
    const path=document.createElementNS(svg.namespaceURI,'path');
    path.setAttribute('d',paths[kind]); svg.append(path); return svg;
  }
  function btn(label,handler,style='',icon) {
    const b=el('button','ph-btn '+style);
    b.type='button'; if(icon)b.append(lineIcon(icon));
    b.append(el('span','',label));
    b.addEventListener('click',event=>run(()=>handler(event)));
    return b;
  }
  function opt(value,label) {
    const o=el('option','',label); o.value=value; return o;
  }
  function typeSelect(label) {
    const t=el('select'); t.setAttribute('aria-label',label);
    for(const [v,text] of Object.entries(types)) t.append(opt(v,text));
    return t;
  }
  function field(label,n) {
    const l=el('label','ph-field');
    l.append(el('span','',label),n);
    return l;
  }
  // Native lazy loading can fetch a screenful of hidden neighbors. Register
  // only actually visible cards, including scroll clips inside the library.
  const pendingImages=new WeakMap();
  const observer=typeof IntersectionObserver==='function'&&new IntersectionObserver(entries=>{
    for(const entry of entries){
      const img=entry.target;
      if(!entry.isIntersecting||!img.isConnected||entry.intersectionRatio<=0)continue;
      const url=pendingImages.get(img);
      if(!url)continue;
      observer.unobserve(img);
      pendingImages.delete(img);
      img.src=url;
    }
  },{threshold:0.001});
  function forgetImages(container){
    if(!observer||!container)return;
    for(const img of container.querySelectorAll('img')){
      observer.unobserve(img);
      pendingImages.delete(img);
    }
  }
  function deferImage(img,src){
    const path=src&&src.replace(/^(\/(?:library|profiles)\/[a-f0-9]{32})\/(?:image|rest\.jpg|portrait\.jpg)$/, '$1/thumb.jpg');
    const url=path?studioPath(path==='/back.jpg'||path==='back.jpg'?'mark.svg':path):null;
    if(url&&(pendingImages.get(img)===url||img.getAttribute('src')===url))return;
    if(observer)observer.unobserve(img);
    pendingImages.delete(img);
    img.removeAttribute('src');
    if(!url)return;
    img.loading='lazy';img.decoding='async';img.fetchPriority='low';
    if(!observer){img.src=url;return}
    pendingImages.set(img,url);
    observer.observe(img);
  }
  function thumb(src,alt) {
    const img=el('img');img.alt=alt;
    deferImage(img,src);
    return img;
  }
  function hint(message='',err=false) {
    ui.info.textContent=message; ui.info.hidden=!message;
    ui.info.classList.toggle('ph-error',err);
  }
  function toast(text) {gs().notice(text)}
  function report(e) {
    const message=e instanceof TypeError?'Could not reach the photo library. Try again.':e?.message||'The library is temporarily unavailable.';
    hint(message,true); toast(message);
  }
  function run(task) {return Promise.resolve().then(task).catch(report)}
  async function request(url,options) {
    const r=await fetch(studioPath(url),{...options,cache:'no-store'});
    let data;
    try{ data=await r.json() }catch{ throw Error('The library did not return a usable response.') }
    if(!r.ok || !data || data.ok===false)throw Error(data?.error||'Could not complete the photo request.');
    return data;
  }
  const looksForStudio = () => [...photos.values()].filter(p=>['outfit','scene'].includes(p.type) && p.status==='ready')
    .sort((a,b)=>b.created_at.localeCompare(a.created_at));
  let publishing=false;
  function publishLooks(){
    if(publishing)return;
    publishing=true;
    queueMicrotask(()=>{
      publishing=false;
      gs()?.catalog?.(looksForStudio());
    });
  }
  function update(p) {
    if(!p||!safeId(p.id)||excluded.has(p.id))return;
    const old=photos.get(p.id);
    if(!old || (old.updated_at||'') < (p.updated_at||'')) {
      photos.set(p.id,p);
      if([old?.type,p.type].some(k=>k==='outfit'||k==='scene'))publishLooks();
    }
    if(!links.has(p.id)){
      try {
        const id=studioPrefs.getItem('avatar.profile.'+p.id);
        if(safeId(id)) links.set(p.id,id);
      } catch {}
    }
  }
  function remember(id,key) {
    links.set(id,key);
    try{studioPrefs.setItem('avatar.profile.'+id,key)}catch{}
  }
  function choose(id,notify=true) {
    if(id&&!photos.has(id))return;
    const changed=id!==selected;
    selected=id;
    if(changed) {
      ui.edit.open=false;
      hint();
    }
    if(notify&&changed) gs().select(id);
    drawGrid(); drawDetails();
  }
  function drawFolders() {
    const folders=new Map();
    for (const p of photos.values()) {
      const path=(p.folder||'').split('/');
      for (let i=1;i<=path.length;i++) {
        const folder=path.slice(0,i).join('/');
        folders.set(folder,(folders.get(folder)||0)+1);
      }
    }
    const prior=ui.folder.value;
    window.ensemble?.refresh();
    ui.folder.replaceChildren(opt('*','All folders · '+photos.size));
    ui.suggestions.replaceChildren();
    for (const key of [...folders.keys()].sort((a,b)=>a.localeCompare(b))) {
      ui.folder.append(opt(key,(key||'Unfiled')+' · '+folders.get(key)));
      if(key)ui.suggestions.append(opt(key,key));
    }
    if(folders.has(prior))ui.folder.value=prior;
    ui.filters.hidden=!photos.size;
    ui.blank.hidden=!!photos.size;
  }
  function drawGrid() {
    const path=ui.folder.value;
    const q=ui.query.value.trim().toLocaleLowerCase();
    const match=Array.from(photos.values()).filter(p=>
      (path==='*'||p.folder===path || (p.folder||'').startsWith(path+'/')) &&
      (!q||[p.name,p.type,p.folder,p.color,p.occasion,p.caption,p.notes,...(p.tags||[])].join(' ').toLocaleLowerCase().includes(q))
    ).sort((a,b)=>(b.created_at||'').localeCompare(a.created_at||''));
    const tiles=new Map([...ui.grid.children].map(b=>[b.dataset.id,b]));
    let index=0;
    for (const p of match.slice(0,visible)) {
      let b=tiles.get(p.id);
      if(!b) {
        b=el('button','ph-tile'); b.type='button'; b.dataset.id=p.id;
        b.append(thumb(photoUrl(p.id),''),el('span'));
        b.onclick=()=>run(()=>choose(p.id));
      }
      const name=label(p)+' · '+(types[p.type]||'Photo');
      b.setAttribute('aria-label',name); b.setAttribute('aria-pressed',String(selected===p.id)); b.title=name;
      b.lastElementChild.textContent=label(p);
      const slot=ui.grid.children[index++];
      if(b!==slot)ui.grid.insertBefore(b,slot||null);
    }
    while(ui.grid.children.length>index){
      forgetImages(ui.grid.lastElementChild);
      ui.grid.lastElementChild.remove();
    }
    ui.grid.hidden=!match.length;
    ui.noResults.hidden=!!match.length||!photos.size;
    ui.more.hidden=match.length<=visible;
  }
  function reveal(p,notify=true) {
    drawFolders();ui.folder.value='*';ui.query.value='';visible=24;
    choose(p.id,notify); ui.grid.scrollTop=0;
  }
  function drawDetails() {
    const p=current();
    ui.detail.hidden=!p;
    if(!p){
      deferImage(ui.previewImage,null);delete ui.previewImage.dataset.id;
      ui.original.removeAttribute('href');ui.preview.removeAttribute('href');
      return;
    }
    ui.edit.hidden=!!p.shared;
    ui.fullBody.hidden=p.shared||!['photo','portrait'].includes(p.type);
    ui.name.textContent=label(p); ui.name.title=p.name;
    ui.spec.textContent=[types[p.type],p.width+' × '+p.height].join(' · ');
    ui.location.textContent=p.folder || 'Unfiled';
    ui.preview.href=ui.original.href=studioPath(photoUrl(p.id));
    if(ui.previewImage.dataset.id!==p.id) {
      deferImage(ui.previewImage,photoUrl(p.id));
      ui.previewImage.dataset.id=p.id;
    }
    ui.previewImage.alt=p.name; ui.caption.textContent=p.caption||''; ui.caption.hidden=!p.caption;
    ui.use.hidden=!['scene','outfit'].includes(p.type);
    ui.use.textContent=p.type==='scene'?'Set scene':'Wear outfit';
    ui.analyze.hidden=!!p.shared||mode()==='manual'; ui.analyze.disabled=analyzing.has(p.id);
    ui.analyze.lastElementChild.textContent=analyzing.has(p.id)?'Analyzing…':'Analyze';
    ui.analyze.title=mode()==='manual'?'Choose a vision model in Settings.':'Send this photo to '+mode();
    const draft=drafts.get(p.id);
    for(const [key,input] of Object.entries(ui.fields)) {
      const v=draft && Object.hasOwn(draft,key)?draft[key]:p[key];
      const next=Array.isArray(v)?v.join(', '):v||'';
      if(input.value!==next)input.value=next;
    }
    ui.save.disabled=!draft;
    const fit=profileOf(p.id);
    ui.appearance.hidden=!ui.use.hidden;
    ui.prepare.hidden=!ui.use.hidden&&!fit;
    const inProgress=Array.from(faces.values()).find(pending);
    ui.prepare.textContent=fit?.status==='ready'?(fit.full_body?'Use full body':'Use face'):pending(fit)?'Preparing…':fit?.status==='error'?'Retry guest':'New guest';
    ui.prepare.disabled=(!!inProgress && fit?.status!=='ready');

    ui.fullBody.textContent=fit?.face_error?'Use two speakers':fit?.full_body?'Set up scene':'Full body';
    ui.fitResult.textContent=fit?.status==='error'?fit.message:'';
    ui.fitResult.hidden=!ui.fitResult.textContent;
    ui.fitResult.className='ph-error';
  }
  function drawFaces() {
    window.makeover?.refresh([...faces.values()],active,offline);
    window.ensemble?.refresh();
    window.personas?.syncPicker();
    ui.worker.textContent=offline?'Connection lost':worker?'Worker online':'Worker offline';
    ui.worker.classList.toggle('ph-online',worker&&!offline);
    const faceItems=[originals,...[...faces.values()].filter(f=>f.status==='ready')];
    const tiles=new Map([...ui.faces.children].map(b=>[b.dataset.key,b]));
    const buttons=[];
    for (const p of faceItems) {
      let b=tiles.get(p.id);
      if(!b){
        b=el('button','ph-face');b.type='button';b.dataset.key=p.id;
        b.append(thumb(p.id==='avatar'?'/back.jpg':p.rest,''),el('span'));
      }
      tiles.delete(p.id);buttons.push(b);
      b.title=p.id==='avatar'?'Restore Avatar':'Activate '+p.name;
      b.setAttribute('aria-pressed',String(active===p.id));
      b.querySelector('img').classList.toggle('wholeThumb',!!p.full_body);
      b.lastElementChild.textContent=label(p)+(p.full_body?' · Full body':'');
      b.onclick=()=>run(()=>activate(p));
    }
    for(const obsolete of tiles.values())forgetImages(obsolete);
    ui.faces.replaceChildren(...buttons);
    const job=[...faces.values()].find(pending);
    ui.status.hidden=!job;
    if(job) {
      ui.transfer.textContent=job.name+' · '+job.progress+'%';
      ui.progress.value=job.progress;
      ui.jobNote.textContent=offline?'Checking the job again shortly.':job.message;
    }
  }
  let portraitVisible=false;
  function showPortrait(solo=true){
    portraitVisible=solo;
    const icon=$('portraitIcon');
    const face=faces.get(active);
    if(icon){
      icon.hidden=!solo;
      icon.classList.toggle('wholeThumb',!!face?.full_body);
      deferImage(icon,solo?(face?.rest||'/back.jpg'):null);
    }
  }
  async function activate(profile,restore=false,persona=null,frame=null) {
    if(!persona && window.personas?.active()){
      toast('Choose Edit in My avatars to change this avatar’s face.');
      return false;
    }
    if(ui.faces.getAttribute('aria-busy')==='true'||(!restore&&window.personas?.isLoading()))return false;
    if(!restore&&!persona&&!$('fullPanel').hidden){
      if(call||mic||turn){toast('End the call or finish the turn before leaving this scene.');return false}
      if(!window.ensemble.leave())return false;
    }
    const name=persona&&persona.id!=='main'?persona.name:profile.name;
    const done=window.personas?.loading(name,{swap:!restore});
    ui.faces.setAttribute('aria-busy','true');
    try{
      const ok=await gs().activate(profile,restore,persona,frame);
      if(ok!==false) {active=profile.id;drawFaces();showPortrait()}
      return ok;
    }finally{ui.faces.removeAttribute('aria-busy');done?.()}
  }
  function poll() {
    clearTimeout(polling);
    if(offline || Array.from(faces.values()).some(pending))
      polling=setTimeout(()=>refreshFaces(),offline?9000:3000);
  }
  async function refreshFaces() {
    const rev=++faceRevision;
    try {
      const data=await request('/profiles');
      if(rev!==faceRevision)return;
      const visibleFaces=new Set(data.profiles.map(f=>f.id));
      for(const id of faces.keys()) if(!visibleFaces.has(id))discard(id);
      worker=!!data.worker;offline=false;
      window.makeover.backends(data.backends||[],data.default_backend);
      const previous=new Map(faces);faces.clear();
      for(const face of data.profiles) {
        const before=previous.get(face.id);
        if(face.photo_id && (face.character===face.id ||
          (face.full_body && !links.has(face.photo_id))))links.set(face.photo_id,face.id);
        faces.set(face.id,face);
        if(pending(before)&&face.status!==before.status) {
          const source=[...links].find(([id,key])=>key===face.id && photos.has(id));
          if(face.character!=='avatar' && source && selected===source[0])gs().uploaded(photos.get(source[0]),face.status);
          if(face.status==='ready')toast(face.name+' is ready. Choose it in Appearance or Photos.');
          else if(face.status==='error')toast(face.message);
        }
      }
    } catch {if(rev!==faceRevision)return;offline=true}
    drawFaces();drawDetails();poll();
  }
  function drawHint() {
    ui.analysisNote.textContent=automatic()?'New uploads go to '+mode()+' for automatic analysis.':
      mode()==='manual'?'Choose a vision model in Settings for photo analysis.':'Analyze sends the selected photo to '+mode()+'.';
  }
  async function analyze(p,auto=false) {
    const vision=mode();
    if(p.shared||vision==='manual'||analyzing.has(p.id))return;
    if(drafts.has(p.id))throw Error('Save or discard your edits before analyzing.');
    if(!auto&&!window.confirm('Send this image to '+vision+' for analysis? The result updates its name, folder, caption and tags. Provider charges may apply.'))return;
    analyzing.add(p.id);drawDetails();
    try{
      const updated=await request('/api/analyze',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({id:p.id,mode:vision,confirm:!auto})});
      update(updated);drawFolders();drawGrid();
      if(selected===p.id)gs().uploaded(updated,fitFor(p.id));
      toast('Filed '+updated.name+' in '+(updated.folder||'Unfiled')+'.');
    }finally{analyzing.delete(p.id);drawDetails()}
  }
  async function upload(files) {
    if(!files.length || ui.add.disabled)return;
    const type=ui.kind.value;
    const initialMode=automatic()?mode():null;
    ui.add.disabled=ui.kind.disabled=true;
    let count=0,failed=0,analysisFailed=0,issue='';
    try {
      for (const file of files) {
        hint('Adding '+file.name+'…');
        try {
          if(file.size>12*1024**2)throw Error('Use images up to 12 MiB each.');
          const params=new URLSearchParams({name:file.name,type});
          const p=await request('/library?'+params,{method:'POST',body:file});
          count++;update(p);reveal(p);
          // Let the configured vision model finish before asking the live
          // conversation to file anything, so the two edits cannot collide.
          if(initialMode && automatic()&&mode()===initialMode) {
            hint('Analyzing '+p.name+'…');
            try{await analyze(p,true)}catch(e){
              analysisFailed++;issue=e.message;
              if(selected===p.id)gs().uploaded(current(),fitFor(p.id));
            }
          }else gs().uploaded(p,'ready');
        } catch(e){failed++;issue=e.message}
      }
    } finally {
      ui.add.disabled=ui.kind.disabled=false;ui.file.value='';
      if(failed||analysisFailed)hint((count?count+' saved. ':'')+(analysisFailed?'Analysis incomplete. ':'')+issue,true);
      else hint(count===1?'Original saved locally.':count+' originals saved locally.');
    }
  }
  async function save() {
    const p=current(), patch=drafts.get(p.id);
    if(!patch)return;
    ui.save.disabled=true;
    try {
      const changed=await request('/library/'+p.id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(patch)});
      if(drafts.get(p.id)===patch)drafts.delete(p.id);
      update(changed);drawFolders();drawGrid();
      if(selected===p.id){ui.edit.open=!!drafts.get(p.id);gs().select(p.id)}
      toast('Photo details saved.');
    }finally{drawDetails()}
  }
  function editor() {
    ui.edit=el('details','ph-edit');
    const summary=el('summary','', 'Edit details');summary.prepend(lineIcon('edit'));
    const form=el('form','ph-form');ui.fields={};
    ui.suggestions=el('datalist');ui.suggestions.id='ph-folders';
    for (const [key,label,max,placeholder] of [
      ['name','Name',128],['type','Use as'],['folder','Folder',320,'Travel/Coast'],
      ['caption','Caption',512],['tags','Tags',4159,'Separate tags with commas'],
      ['color','Color',80],['occasion','Occasion',128],['notes','Notes',6000]
    ]) {
      const input=key==='type'?typeSelect(label):el(['notes','caption'].includes(key)?'textarea':'input');
      input.name=key;input.autocomplete='off';
      if(max)input.maxLength=max;
      if(placeholder)input.placeholder=placeholder;
      if(key==='name')input.required=true;
      if(key==='folder')input.setAttribute('list',ui.suggestions.id);
      if(key==='notes')input.rows=3;
      input.addEventListener('input',()=>{
        drafts.set(selected,{...drafts.get(selected),[key]:input.value});
        ui.save.disabled=false;
      });
      ui.fields[key]=input;form.append(field(label,input));
    }
    ui.save=el('button','ph-btn ph-primary','Save');ui.save.type='submit';
    const reset=btn('Discard',()=>{drafts.delete(selected);drawDetails();ui.edit.open=false});
    form.onsubmit=e=>{e.preventDefault();run(save)};
    form.append(ui.suggestions,group(ui.save,reset));ui.edit.append(summary,form);
    return ui.edit;
  }
  function details() {
    const d=ui.detail=el('div','ph-detail');d.hidden=true;
    ui.preview=el('a','ph-preview');ui.previewImage=thumb('','');ui.preview.append(ui.previewImage);
    ui.original=el('a','ph-original','View original');ui.original.append(lineIcon('arrow'));
    for(const a of [ui.preview,ui.original]){a.target='_blank';a.rel='noopener noreferrer'}
    ui.name=el('strong','ph-title');ui.spec=el('small');ui.location=el('small','ph-place');
    const info=el('div','ph-summary');info.append(ui.name,ui.location,ui.spec,ui.original);
    const clear=el('button','ph-clear');
    clear.type='button';clear.title='Clear photo selection';
    clear.setAttribute('aria-label',clear.title);clear.append(lineIcon('close'));
    clear.onclick=()=>{choose('');ui.query.focus()};
    ui.caption=el('p','ph-caption');
    ui.use=btn('Apply',()=>gs().usePhoto(current()),'ph-primary');
    ui.appearance=btn('Try as Avatar',()=>window.makeover.preview(current()));
    ui.prepare=btn('New guest',()=>{
      const fit=profileOf(selected);
      if(fit?.status==='ready')return activate(fit,false,null,fit.full_body?'full':null);
      return window.makeover.preview(current(),fit,'guest');
    });
    ui.fullBody=btn('Full body',()=>window.ensemble.open(current(),!!profileOf(current().id)?.face_error));
    ui.fitResult=el('p');
    ui.analyze=btn('Analyze',()=>analyze(current()),'','star');
    d.append(group(ui.preview,info,clear),ui.caption,group(ui.use,ui.appearance,ui.prepare,ui.fullBody,ui.analyze),ui.fitResult,editor());
    return d;
  }
  function administration() {
    const panel=ui.manage=el('details','ph-admin');
    panel.id='catalogAdmin';
    panel.append(el('summary','','Manage shared catalog'));
    const source=el('select'),name=el('input'),consent=el('input'),withdraw=el('select');
    source.id='shareSource'; name.id='shareName'; consent.id='shareConfirm'; withdraw.id='withdrawSource';
    name.type='text'; name.maxLength=48; name.autocomplete='off';
    name.placeholder='Choose a name everyone can see';
    consent.type='checkbox';
    const rights=el('label','ph-row');
    rights.append(consent, el('span','','I have permission to share this copy with all studio users.'));
    const preview=thumb('','');preview.className='ph-catalog-preview';preview.hidden=true;
    const note=el('p','ph-info');note.setAttribute('role','status');
    const share=btn('Share copy',submit,'ph-primary'),remove=btn('Withdraw copy',takeBack);
    share.id='shareSubmit';remove.id='withdrawSubmit';
    panel.append(el('p','','Everyone with studio access can use the copy. It includes the image and, for a face, its expression data. Notes, settings and future edits stay private.'),
      field('Your ready items',source),preview,field('Shared name',name),rights,share,note,
      field('Shared copies',withdraw),remove);
    let busy=false,version=0;
    const choices=new Map();
    function check(){
      share.disabled=busy||!source.value||!name.value.trim()||!consent.checked;
      remove.disabled=busy||!withdraw.value;
      source.disabled=withdraw.disabled=consent.disabled=name.disabled=busy;
    }
    function message(text,error=false){
      note.textContent=text;note.classList.toggle('ph-error',error);
    }
    function reset(){
      consent.checked=false;name.value='';
      const item=choices.get(source.value);
      preview.hidden=!item;preview.removeAttribute('src');
      if(item)preview.src=studioPath(item.kind==='profile'?item.rest:item.url);
      check();
    }
    async function list(){
      const id=++version;
      choices.clear();
      source.replaceChildren(opt('','Choose a face, outfit or scene'));
      withdraw.replaceChildren(opt('','Choose a shared copy'));
      reset();
      if(!panel.open)return;
      await review(true);
      const {items}=await request('/catalog/shared');
      if(!panel.open||id!==version)return;
      for(const p of [...faces.values(),...looksForStudio()]){
        if(p.shared||p.status!=='ready')continue;
        const kind=p.type||'profile';
        choices.set(p.id,{...p,kind});
        source.append(opt(p.id,(kind==='profile'?'Face':types[kind])+' · '+p.name+' · '+p.id.slice(0,6)));
      }
      for(const p of items)withdraw.append(opt(p.id,(p.kind==='profile'?'Face':types[p.kind])+' · '+p.name+' · '+p.id.slice(0,6)));
      check();
    }
    async function apply(action,body,success){
      busy=true;check();message('Updating catalog…');
      try{
        await request('/catalog/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,confirm:true})});
        message(success);await list();
        if(!panel.open)await review(true);
      } catch(e){message(e.message,true)}
      finally{busy=false;check()}
    }
    async function submit(){
      const item=choices.get(source.value);
      if(share.disabled||!item)return;
      await apply('promote',{id:item.id,kind:item.kind,name:name.value.trim()},'Shared copy added.');
    }
    async function takeBack(){
      if(remove.disabled||!confirm('Withdraw “'+withdraw.selectedOptions[0].textContent+'” for everyone? The original stays private.'))return;
      await apply('withdraw',{id:withdraw.value},'Shared copy withdrawn.');
    }
    source.onchange=reset;
    name.oninput=()=>{consent.checked=false;check()};
    consent.onchange=withdraw.onchange=check;
    panel.ontoggle=()=>{message('');run(list)};
    reset();
    return panel;
  }
  function build() {
    root.addEventListener('keydown',e=>{if(e.target.matches('input,select,textarea'))e.stopPropagation()});
    const title=el('h2','','Photo library');
    ui.file=el('input');ui.file.type='file';ui.file.multiple=true;ui.file.accept='image/png,image/jpeg,image/webp';ui.file.hidden=true;
    ui.file.onchange=()=>run(()=>upload([...ui.file.files]));
    ui.kind=typeSelect('Upload type');ui.kind.className='ph-kind';
    ui.add=btn('Add photos',()=>ui.file.click(),'ph-primary','add');
    ui.help=el('small','ph-help','JPEG, PNG or WebP · Up to 12 MiB each');
    ui.analysisNote=el('small','ph-help');
    ui.info=el('p','ph-info');ui.info.hidden=true;ui.info.setAttribute('role','status');
    ui.blank=el('div','ph-empty');ui.blank.append(lineIcon('photo'),el('strong','','Your library is empty'),el('p','','Add a portrait to animate, a scene for the window or a look to try on.'));
    ui.folder=el('select');ui.folder.setAttribute('aria-label','Browse folders');
    const chooser=group(lineIcon('folder'),ui.folder);chooser.classList.add('ph-filter');
    ui.query=el('input');ui.query.type='search';ui.query.placeholder='Search photos';ui.query.setAttribute('aria-label','Search photos');
    const search=group(lineIcon('search'),ui.query);search.classList.add('ph-filter');
    ui.filters=el('div','ph-filters');ui.filters.append(chooser,search);ui.filters.hidden=true;
    const clear=()=>{visible=24;drawGrid();ui.grid.scrollTop=0};
    ui.folder.onchange=clear;ui.query.oninput=clear;
    ui.grid=el('div','ph-grid');ui.grid.hidden=true;
    ui.noResults=el('p','ph-info','No matches. Try another folder or search.');ui.noResults.hidden=true;
    ui.more=btn('Show more',()=>{visible+=24;drawGrid()});ui.more.hidden=true;
    const facesTitle=el('strong','','Faces');
    ui.worker=el('small','ph-worker','Checking Worker…');
    ui.status=el('div','ph-job');ui.status.hidden=true;
    ui.transfer=el('span');ui.progress=el('progress');ui.progress.max=100;ui.progress.setAttribute('aria-label','Face preparation');
    ui.jobNote=el('small');ui.status.append(ui.transfer,ui.progress,ui.jobNote);
    ui.faces=el('div','ph-faces');
    const faceTitle=group(facesTitle,ui.worker);faceTitle.classList.add('ph-face-title');
    root.append(title,ui.file,group(ui.kind,ui.add),ui.help,ui.analysisNote,ui.info,ui.blank,ui.filters,ui.grid,ui.noResults,ui.more,details(),faceTitle,ui.status,ui.faces);
    if(studioAdmin)root.insertBefore(administration(),ui.blank);
    drawHint();drawFaces();
  }
  function photoUpdated(obj) {
    const p=obj?.photo||obj;
    if(!safeId(p?.id)||excluded.has(p.id))return;
    update(p);drawFolders();drawGrid();
    if(selected===p.id){
      drawDetails();
      if(drafts.has(p.id))toast('Avatar updated the photo. Your unsaved fields are still open.');
    }
  }
  function openPhoto(obj) {
    const p=obj?.photo||obj;
    if(!safeId(p?.id)||excluded.has(p.id))return;
    update(p);reveal(p);
  }
  async function refresh() {
    const rev=++photoRevision;
    drawHint();
    await Promise.all([refreshFaces(),request('/library').then(data=>{
      if(rev!==photoRevision)return;
      const visibleIds=new Set(data.photos.map(p=>p.id));
      for(const id of photos.keys()) if(!visibleIds.has(id))discard(id);
      for(const p of data.photos){excluded.delete(p.id);update(p)}
      publishLooks();
      drawFolders();drawGrid();drawDetails();
    })]);
    if(rev===photoRevision)await window.personas?.refresh();
  }
  function discard(id,spoken=false) {
    excluded.add(id);
    photos.delete(id);
    links.delete(id);
    drafts.delete(id);
    faces.delete(id);
    if(selected===id)choose('');
    if(active===id){active='avatar';showPortrait(portraitVisible)}
    window.ensemble?.revoke(id);
    gs().revoke(id,spoken);
    window.makeover.revoke(id);
  }
  function visibilityChanged(m) {
    if(m.hidden&&safeId(m.id)){
      discard(m.id,true);
      drawFolders();drawGrid();drawDetails();drawFaces();publishLooks();
    }
    if(ui.manage?.open) ui.manage.open=false;
    return review(true);
  }
  function review(force=false) {
    if(demoMode)return;
    if(!root)return init();
    if(force)return run(refresh);
    if(!reviewing)reviewing=run(refresh).finally(()=>{reviewing=null});
    return reviewing;
  }
  function init() {
    if(ready)return ready;
    root=document.getElementById('photos');
    if(!root)return;
    build(); ready=review();return ready;
  }
  function addOutfit(){
    if(ui.add.disabled)return;
    ui.kind.value='outfit';
    panel('photos');
    ui.file.click();
  }
  window.gallery={current,activate,showPortrait,deferImage,forgetImages,activeFace:()=>active,
    fullPhotos:()=>[...photos.values()].filter(p=>!p.shared&&['photo','portrait'].includes(p.type)&&p.status==='ready'),
    readyFaces:()=>[...faces.values()].filter(f=>f.status==='ready'),
    hasFace:id=>faces.has(id),visibilityChanged,refreshFaces,request,find:id=>photos.get(id),init,context,photoUpdated,openPhoto,review,looksForStudio,addOutfit};
})();
