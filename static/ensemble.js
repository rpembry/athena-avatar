/* Private scenes stay in this tab until saved. Never cache faces or consent in browser storage. */
(() => {
  'use strict';
  if (demoMode) return;
  const entry = document.createElement('button');
  entry.id='fullBody'; entry.type='button'; entry.textContent='Full body';
  entry.title='Set up a full-body scene with one or two speakers';
  $('original').before(entry);
  const root=document.createElement('section');
  root.id='fullPanel'; root.hidden=true;
  root.setAttribute('aria-label','Full-body scene');
  $('closet').prepend(root);
  const speakerBadge=document.createElement('span');
  speakerBadge.id='fullSpeaker';speakerBadge.setAttribute('role','status');speakerBadge.hidden=true;
  document.querySelector('.screen').append(speakerBadge);
  const banner=document.createElement('div');
  banner.id='fullSceneBar';banner.hidden=true;
  banner.innerHTML='<strong></strong><button type="button">Exit scene</button>';
  document.querySelector('.deck').prepend(banner);
  const voices=preferences.voices.map(v=>new Option(v[0].toUpperCase()+v.slice(1),v).outerHTML).join('');
  const speakers=[1,2].map(n=>`
    <div class="fullPerson" id="fullPerson${n}">
      <button type="button" id="fullTab${n}" aria-label="Adjust speaker ${n}">${n}</button>
      <label>Name ${n}<input type="text" id="fullName${n}" maxlength="48" autocomplete="off" value="Model ${n}"></label>
      <label>Voice ${n}<select id="fullVoice${n}">${voices}</select></label>
    </div>`).join('');
  const slotMarkup=[1,2].map(n=>`
    <section class="fullSlot" id="fullSlot${n}" aria-label="Speaker ${n}">
      <div class="fullPair">
        <label>Avatar ${n}<select id="fullPersona${n}"></select></label>
        <label>Face ${n}<select id="fullFace${n}"></select></label>
      </div>
      <p id="fullTip${n}" class="fullHint"></p>
      <button type="button" id="fullCrop${n}">Prepare face ${n} from photo</button>
      <details class="fullMore">
        <summary>Outfit and color</summary>
        <label>Outfit overlay<select id="fullFit${n}"></select></label>
        <div class="fullRow">
          <label class="fullTint">Fabric tint<input type="color" value="#446681" id="fullTint${n}"></label>
          <button type="button" id="fullNatural${n}">Original color</button>
        </div>
        <p class="fullHint">Use a single-person photo in the same pose. Close-ups preview tops only. Fit is approximate.</p>
      </details>
    </section>`).join('');
  root.innerHTML=`
    <div class="fullRow fullHeading"><h2 id="fullTitle">Full body</h2><button type="button" id="fullExit">Exit</button></div>
    <fieldset id="fullInputs">
      <label id="coupleLabel" hidden>Couple name<input type="text" id="coupleName" maxlength="80" autocomplete="off" placeholder="Name this couple"></label>
      <div class="fullRow">
        <label>Private photo<select id="fullPhoto"></select></label>
        <button type="button" id="fullUpload">Upload</button>
        <input type="file" hidden id="fullFile" accept="image/png,image/jpeg,image/webp">
      </div>
      <p id="fullIntro">Choose or upload a photo with one or two clear faces. The faces move while the bodies stay still.</p>
      <div id="fullSetup" hidden>
        <label id="fullPeople">People<select id="fullCount"><option value="1">One</option><option value="2">Two</option></select></label>
        <label class="fullCheck"><input type="checkbox" id="fullRights">I have permission from every person shown to use and animate this photo. All are fully clothed adults and none are public figures.</label>
        <div id="fullMap">
          <img id="fullImage" alt="Place the numbered boxes tightly around the faces" draggable="false">
          <button type="button" id="fullBox1" aria-label="Place face 1"><span>1</span></button>
          <button type="button" id="fullBox2" aria-label="Place face 2"><span>2</span></button>
        </div>
        <div class="fullRow fullPlacement">
          <details class="fullMore">
            <summary>Adjust face size</summary>
            <p class="fullHint">Drag a box, tap a face or use arrow keys to move the selected box.</p>
            <div class="fullPair fullSizes">
              <label>Width<input type="range" min=".02" max=".65" step=".001" id="fullWidth"></label>
              <label>Height<input type="range" min=".02" max=".65" step=".001" id="fullHeight"></label>
            </div>
          </details>
          <button type="button" id="fullDetect">Find faces</button>
        </div>
        ${speakers}
        <p class="fullHint" id="fullPersonHint">Tap a number to choose that person’s face and outfit.</p>
        ${slotMarkup}
        <div class="fullPair fullActions">
          <button type="button" id="fullPreview">Preview scene</button>
          <button type="button" id="fullActivate">Use scene</button>
        </div>
        <button type="button" id="coupleSave" hidden>Save couple</button>
      </div>
    </fieldset>
    <p id="fullStatus" role="status" aria-live="polite"></p>
    <button type="button" id="fullCollection">My avatars</button>`;
  const count=()=>Number($('fullCount').value);
  const number=i=>i+1;
  const field=(key,i)=>$('full'+key+number(i));
  const slots=[0,1];
  const boxes=[],tints=['',''],customVoices=['',''];
  let pairMode=false,saved=null,stale=false,saving=false,dirty=false;
  let source=null, index=0, active=null, preview=false, displayed=[], rendering=false, busy=false, epoch=0, detected=false;
  let editVersion=0,shownVersion=-1,outfitVersion=0,finishRender=null;
  let menuVersion=0,photoMenu=null;
  const permitted=()=>source&&$('fullRights').checked;
  const guarded=(fn)=>async()=>{
    if(busy)return;
    const version=epoch;
    busy=$('fullInputs').disabled=true;
    try{await fn(version)}
    catch(e){if(epoch===version)status(e.message||'Could not prepare the scene.',true)}
    finally{if(epoch===version){busy=$('fullInputs').disabled=false;check()}}
  };
  function status(text,error=false){
    $('fullStatus').textContent=text;
    $('fullStatus').classList.toggle('fullError',error);
  }
  function list(node,options){
    const prior=node.value;
    if(node.options.length===options.length&&options.every(([v,n],i)=>node.options[i].value===v&&node.options[i].text===n))return;
    node.replaceChildren(...options.map(([v,n])=>new Option(n,v)));
    if(options.some(([v])=>v===prior))node.value=prior;
  }
  const avatarOptions=()=>window.personas?.available() || [];
  function bindAvatar(i,changed=false){
    const row=avatarOptions().find(p=>p.id===field('Persona',i).value);
    field('Name',i).readOnly=field('Face',i).disabled=!!row;
    if(row){
      field('Name',i).value=row.name;
      field('Face',i).value=row.profile;
    }else if(changed){
      field('Name',i).value='Model '+number(i);
      field('Face',i).value='';
    }
    const voice=field('Voice',i);
    voice.value=row?.voice||customVoices[i]||preferences.settings['voice'+number(i)]||['cedar','marin'][i];
    voice.disabled=!!row;
    voice.title=row?'Edit this voice in My avatars':'Voice for this scene';
    field('Crop',i).hidden=!!row||!!field('Face',i).value;
    field('Tip',i).textContent=row?'Edit this person’s name, face and voice in My avatars.':
      field('Face',i).value?'':'For animation, choose a prepared face or prepare one from this photo.';
  }
  function refresh(){
    if(root.hidden)return;
    const photos=gallery.fullPhotos();
    const profiles=gallery.readyFaces();
    const outfits=gallery.looksForStudio().filter(p=>p.type==='outfit');
    const choice=p=>[p.id,p.name+(p.shared?' · Shared':'')];
    if(source&&!photos.some(p=>p.id===source.id)){revoke(source.id);return}
    if(photoMenu?.choices.some(c=>!photos.some(p=>p.id===c.photo)))refreshPhotoMenu();
    for(const s of displayed){
      if(s.persona&&!avatarOptions().some(p=>p.id===s.persona&&p.profile===s.profile&&p.name===s.name)){revoke(s.persona);return}
      if(s.profile&&s.profile!=='avatar'&&!profiles.some(f=>f.id===s.profile)){revoke(s.profile);return}
      if(s.wardrobe&&!outfits.some(p=>p.id===s.wardrobe)){revoke(s.wardrobe);return}
    }
    list($('fullPhoto'),[['','Choose a photo'],...photos.map(p=>[p.id,[p.name,p.folder].filter(Boolean).join(' · ')])]);
    for(const i of slots){
      list(field('Face',i),[['','Photo only · still'],['avatar','Avatar'],...profiles.map(choice)]);
      list(field('Fit',i),[['','As photographed'],...outfits.map(choice)]);
      const old=field('Persona',i).value;
      list(field('Persona',i),[['','Custom speaker'],...avatarOptions().map(choice)]);
      bindAvatar(i,old!==field('Persona',i).value);
    }
    check();
  }
  function check(){
    const pair=count()===2;
    $('fullTitle').textContent=saved?'Edit couple':pairMode?'New couple':'Full body';
    $('fullIntro').hidden=!!source;
    $('fullIntro').textContent=pairMode?'Choose a private photo with two clear faces. You can reuse prepared faces and set both voices here.':'Choose a private photo of one or two people. The faces move while the bodies stay still.';
    $('fullPeople').hidden=pairMode;
    $('coupleLabel').hidden=$('coupleSave').hidden=$('fullPersonHint').hidden=!pair;
    $('coupleSave').textContent=saved?'Save changes':'Save couple';
    $('coupleSave').disabled=stale||!permitted();
    $('fullCollection').disabled=$('fullExit').disabled=saving;
    $('fullSetup').hidden=!source;
    $('fullDetect').disabled=!permitted();
    $('fullPreview').disabled=!permitted();
    $('fullActivate').disabled=stale||!permitted();
    for(const i of slots) field('Crop',i).disabled=!permitted();
  }
  function boxDefault(i){
    const ratio=source.width/source.height;
    const w=Math.min(.24,.105/ratio),h=w*ratio*1.26;
    return {x:(count()===1?.5:i?.70:.30)-w/2,y:.09,w,h};
  }
  function draw(){
    for(const i of slots){
      const b=boxes[i],el=field('Box',i);
      el.hidden=i>=count();
      el.setAttribute('aria-pressed',String(i===index));
      if(b)Object.assign(el.style,{left:b.x*100+'%',top:b.y*100+'%',width:b.w*100+'%',height:b.h*100+'%'});
      field('Person',i).hidden=i>=count();
      field('Tab',i).setAttribute('aria-pressed',String(i===index));
      field('Slot',i).hidden=i!==index;
      field('Natural',i).disabled=!tints[i];
    }
    const b=boxes[index];
    if(b){$('fullWidth').value=b.w;$('fullHeight').value=b.h}
  }
  function edit(){
    ++editVersion;dirty=true;
    clearPhotoMenu();
    if(active||preview) status('Changes are staged. Preview again or choose Use scene to apply.');
  }
  function move(cx,cy,w=boxes[index].w,h=boxes[index].h){
    boxes[index]={x:Math.max(0,Math.min(1-w,cx-w/2)), y:Math.max(0,Math.min(1-h,cy-h/2)), w,h};
    draw();edit();
  }
  function defaults(){
    index=0;
    for(const i of slots)boxes[i]=boxDefault(i);
    draw();
  }
  function speaker(slot,name='',voice=''){
    const s=active?.slots[slot];
    const on=Number.isInteger(slot)&&!!s;
    speakerBadge.hidden=!on;
    speakerBadge.textContent=on?(name||s.name)+(voice?' · '+voice:''):'';
    window.fullframe?.speaker(on?slot:null);
    return on;
  }
  function clearStage(){
    clearPhotoMenu();
    if(!active&&!preview&&!rendering)return;
    rendering=false;
    finishRender?.();
    ++outfitVersion;
    if(active){
      window.makeover?.clearQueue?.();
      window.makeover?.clear?.();
    }
    if(turn||call||mic)endMic();
    speaker(null);active=null;preview=false;displayed=[];
    banner.hidden=true;banner.firstElementChild.textContent='';
    window.personas?.voiceLabel();
    document.body.classList.remove('fullView','fullDraft');
    void fullframe.exit().catch(()=>alertUser('Reload the studio to restore the original view.'));
  }
  function select(photo,keepPeople=false){
    clearStage();
    source=photo||null;
    $('fullRights').checked=false;
    $('fullPhoto').value=source?.id||'';
    $('fullCount').value=pairMode?'2':'1';
    detected=pairMode;
    if(!keepPeople)for(const i of slots){
      customVoices[i]='';
      field('Persona',i).value='';
      bindAvatar(i,true);
      field('Fit',i).value='';tints[i]='';
      field('Tint',i).value='#446681';
    }
    if(source){
      const ratio=source.width/source.height;
      $('fullMap').style.setProperty('--photo-ratio',ratio);
      $('fullImage').src=studioPath(source.url);
      defaults();
    }else $('fullImage').removeAttribute('src');
    check();status(source?'Confirm permission to find faces locally.':'');
  }
  function resetPair(){
    saved=null;
    pairMode=dirty=stale=false;
    $('coupleName').value='';
    for(const detail of root.querySelectorAll('details'))detail.open=false;
  }
  function open(photo,pair=false){
    if(!loaded||window.personas?.isLoading?.()||!window.fullframe){alertUser('Wait until the studio is ready.');return}
    if(busy){alertUser('Wait for the current photo to finish loading.');return false}
    const chosen=photo&&gallery.fullPhotos().find(p=>p.id===photo.id);
    if(pair&&!chosen){
      alertUser('Choose an available private photo first.');return false;
    }
    // Outside the couple editor a photo always starts its own draft.
    if(chosen&&!root.hidden&&!leave())return false;
    root.hidden=false;panel('ward');refresh();
    if(pair){
      resetPair();
      select(chosen);
      $('fullCount').value='2';detected=true;defaults();check();
      status('Confirm permission for both people. Then check each box and prepare the faces separately.');
    }else if(chosen)select(chosen);
    if(source&&makeover.proposal()?.photo?.id===source.id)makeover.clear();
    root.scrollIntoView({block:'start',behavior:'smooth'});
    return true;
  }
  function exit(){
    ++epoch;saving=busy=$('fullInputs').disabled=false;
    resetPair();
    select(null);
    root.hidden=true;
    // Changing directly to a new pair or face must not load a fallback solo.
    queueMicrotask(()=>{if(root.hidden&&!active)window.studio?.resumeSolo?.()});
    for(const node of root.querySelectorAll('select:not(#fullCount):not([id^=fullVoice])'))node.replaceChildren();
  }
  function revoke(id){
    if(root.hidden)return;
    if(saved?.id!==id&&source?.id!==id&&!displayed.some(s=>s.profile===id||s.wardrobe===id||s.persona===id)
       &&!slots.some(i=>field('Face',i).value===id||field('Fit',i).value===id||field('Persona',i).value===id))return;
    exit();
    alertUser('A scene item is no longer available. Restored your regular studio.');
  }
  const post=(path,data)=>gallery.request(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...data,confirm:true})});
  async function detect(version){
    if(!permitted())return;
    status('Finding faces locally…');
    const data=await post('/body/detect',{photo:source.id});
    if(epoch!==version)return;
    if(data.width>0&&data.height>0)$('fullMap').style.setProperty('--photo-ratio',data.width/data.height);
    const found=data.boxes;
    if(!Array.isArray(found)||!found.length||found.length>2){
      status('Choose a clearer photo of one or two people, or adjust the boxes manually.',true);return;
    }
    if(!detected)$('fullCount').value=String(found.length);
    detected=true;
    if(count()!==found.length){status('The number of faces differs from your selection. Check the photo and boxes.',true);return}
    if(active)edit();
    index=0;found.forEach((b,i)=>{boxes[i]={x:b.x,y:b.y,w:b.w,h:b.h}});
    draw();check();status('Check each box and choose a face for each speaker.');
  }
  async function crop(i,version){
    if(!permitted())return;
    if(makeover.proposal())throw Error('Finish the existing proposal before preparing a face.');
    status('Preparing a private portrait…');
    const p=await post('/body/crop',{photo:source.id,box:boxes[i]});
    if(epoch!==version)return;
    gallery.photoUpdated(p);
    await makeover.preview(p,null,'avatar',field('Name',i).value.trim()||'Model '+number(i));
    if(epoch!==version)return;
    status('Review the crop for speaker '+number(i)+'. After preparation, select the finished face here.');
  }
  function snapshot(animate){
    const people=slots.slice(0,count()).map(i=>({
      ...(field('Persona',i).value?{persona:field('Persona',i).value}:customVoices[i]?{voice:customVoices[i]}:{}),
      name:field('Name',i).value.trim(),profile:field('Face',i).value,
      wardrobe:field('Fit',i).value,tint:tints[i],...boxes[i]
    }));
    if(people.some(s=>!s.name))throw Error('Give each speaker a name.');
    if(people.some(s=>!/^[\p{L}\p{M}\p{N} '’.\-]+$/u.test(s.name)||!/[\p{L}\p{N}]/u.test(s.name)))throw Error('Use a short name with letters or numbers for each speaker.');
    if(people.length===2){
      const [a,b]=people;
      const names=people.map(s=>s.name.normalize('NFKC').toLowerCase().match(/[\p{L}\p{N}]+/gu).join(' ')+' ');
      if(names[0].startsWith(names[1])||names[1].startsWith(names[0]))throw Error('Give each speaker a distinct name.');
      if(Math.min(a.x+a.w,b.x+b.w)>Math.max(a.x,b.x) && Math.min(a.y+a.h,b.y+b.h)>Math.max(a.y,b.y))throw Error('Separate the two face boxes before continuing.');
    }
    if(people.some(s=>Math.min(s.w,s.h)*Math.min(source.width,source.height)<8))throw Error('Choose a larger face area.');
    if(animate&&people.some(s=>!s.profile)){
      index=people.findIndex(s=>!s.profile);draw();
      throw Error('For speaker '+number(index)+', select a prepared face or choose Prepare face.');
    }
    return people;
  }
  function couple(row=null,activate=false,initial=false){
    if(!loaded||busy||window.personas?.isLoading?.()||!window.fullframe)throw Error('Wait for the studio to finish loading.');
    const photo=row&&gallery.fullPhotos().find(p=>p.id===row.scene?.photo);
    if(row&&(!photo||!row.available||!row.scene?.confirm||row.scene.slots.length!==2))
      throw Error('This couple is unavailable. Check the photo and prepared faces.');
    if(!root.hidden&&!leave())return false;
    if(!open())throw Error('The studio is unavailable. Try again.');
    resetPair();
    pairMode=true;saved=row;
    select(photo);
    if(!row){
      $('coupleName').focus({preventScroll:true});
      return;
    }
    $('coupleName').value=row.name;
    row.scene.slots.forEach((s,i)=>{
      const {x,y,w,h}=s;
      boxes[i]={x,y,w,h};
      tints[i]=s.tint||'';
      customVoices[i]=s.voice||'';
      field('Persona',i).value=s.persona||'';
      field('Name',i).value=s.name;
      field('Face',i).value=s.profile;
      field('Fit',i).value=s.wardrobe||'';
      field('Tint',i).value=s.tint||'#446681';
      bindAvatar(i);
      if(field('Persona',i).value!==(s.persona||'')||field('Face',i).value!==s.profile||
        field('Name',i).value!==s.name||field('Fit',i).value!==(s.wardrobe||'')){
        exit();
        throw Error('The speakers or outfits changed. Reopen My avatars to refresh.');
      }
    });
    $('fullRights').checked=true;
    draw();check();status('Edit either speaker and save your changes, or choose Use scene.');
    if(activate)return stageScene(true,!initial)();
  }
  function checkCouples(rows){
    if(!saved||saving)return;
    const pair=rows.find(p=>p.id===saved.id);
    if(!pair?.available){revoke(saved.id);return}
    if(pair.revision>saved.revision){
      stale=true;
      clearPhotoMenu();
      check();status('This couple changed elsewhere. Reopen it in My avatars.',true);
    }
  }
  async function saveCouple(version){
    if(!permitted()||count()!==2||stale)return;
    const name=$('coupleName').value.trim();
    if(!name)throw Error('Enter a name for your couple.');
    const people=snapshot(true);
    for(const [i,s] of people.entries())if(!s.persona)s.voice=field('Voice',i).value;
    const scene={photo:source.id,slots:people,confirm:true};
    const change=saved?{action:'edit',id:saved.id,revision:saved.revision}:{action:'create'};
    saving=true;check();status('Saving to My avatars…');
    try{
      const result=await gallery.request('/couples',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...change,name,scene})});
      if(version!==epoch)return;
      saved=result.item;pairMode=true;dirty=false;
      window.makeover.savedCouples(result.items);
      $('coupleName').value=saved.name;
      for(const [i,s] of people.entries())customVoices[i]=s.voice||'';
      // Voice and name edits can apply to the next turn without reloading
      // either face. Leave the current turn and its audio entirely alone.
      const sameFrame=active?.photo===scene.photo&&active.slots.length===2&&people.every((s,i)=>
        ['x','y','w','h','profile','persona','wardrobe','tint'].every(k=>active.slots[i][k]===s[k]));
      if(sameFrame){
        displayed=people;active=scene;shownVersion=editVersion;
        banner.firstElementChild.textContent=saved.name;window.personas.voiceLabel();
        status('Saved in My avatars. The selected voices apply on the next live turn. Preview replays the same recording.');
      }else status('Saved in My avatars. Choose Use scene to apply this couple.');
      refreshPhotoMenu();
    }finally{saving=false;check()}
  }
  function stageScene(animate,newChat=false){
    return guarded(async version=>{
      if(!permitted()||stale)return;
      if(phase!=='idle'||turn||mic)throw Error('Finish the current turn and end the call before changing scenes.');
      const people=snapshot(animate);
      const done=window.personas?.loading?.(saved?.name||people.map(p=>p.name).join(' & '),{swap:animate});
      const finish=()=>{if(finishRender===finish){finishRender=null;done?.()}};
      finishRender=finish;
      try{
        clearPhotoMenu();
        stopExtraMotion();rendering=true;status('Loading the scene…');
        try{
          if(animate)await fullframe.activate(source,people);
          else await fullframe.preview(source,people);
        }catch(e){if(version===epoch)clearStage();throw e}
        if(version!==epoch)return;
        if(newChat)window.personas.clearChat();
        rendering=false;displayed=people;
        active=animate?{photo:source.id,slots:people,confirm:true}:null;preview=!animate;
        document.body.classList.add('fullView');
        document.body.classList.toggle('fullDraft',preview);
        banner.hidden=false;
        const label=(saved&&!dirty)?saved.name:people.map(s=>s.name).join(' & ');
        banner.firstElementChild.textContent=(preview?'Preview · ':'')+label;
        shownVersion=editVersion;window.personas.voiceLabel();
        refreshPhotoMenu();
        const hint=document.querySelector('meta[name="studio-paid"]')?.content==='no'
          ?'Preview uses the same recorded voice. Live calls are unavailable on this account.'
          :'Preview uses the same configured recording. Start a call to hear the selected voices.';
        status(animate?'Scene active. '+hint:'Preview only. Choose a prepared face for each person, then Use scene.');
        if(matchMedia('(max-width:950px)').matches)$('studio').scrollIntoView({behavior:'smooth',block:'start'});
      }catch(err){if(version===epoch)alertUser(err.message);throw err}
      finally{finish()}
    });
  }
  // Pin the currently displayed assignment, never just a speaker index.
  function outfitTarget(which){
    if(!active||busy||saving||stale||!permitted()||rendering||shownVersion!==editVersion||saved&&dirty)return null;
    const slot=typeof which==='string'?active.slots.findIndex(p=>p.name===which):which;
    if(!Number.isInteger(slot)||!active.slots[slot])return null;
    return Object.freeze({scene:active,slot,name:active.slots[slot].name,pair:saved,version:shownVersion,
      photoId:source.id,pairRevision:saved?.revision});
  }
  function outfitCurrent(t){
    return !!t&&!!active&&active===t.scene&&active.slots[t.slot]?.name===t.name&&
      active.photo===t.photoId&&source?.id===t.photoId&&saved?.revision===t.pairRevision&&
      saved===t.pair&&!stale&&!rendering&&permitted()&&t.version===editVersion;
  }
  function applyOutfit(target,photo,options){
    return applyChange(target,photo,false,options);
  }
  function applyPhoto(target,photo,options){
    return applyChange(target,photo,true,options);
  }
  function clearPhotoMenu(){
    ++menuVersion;
    if(photoMenu?.progress&&$('wardrobeProgress')?.querySelector('span')?.textContent===photoMenu.progress)
      window.makeover?.wardrobeProgress?.('');
    photoMenu?.label.remove();
    photoMenu=null;
  }
  async function refreshPhotoMenu(){
    clearPhotoMenu();
    const panel=$('playingCouple'),pair=saved,scene=active,version=menuVersion;
    if(!panel||!pair||!scene||scene.slots.length!==2||pair.scene?.photo!==scene.photo)return;
    const current=()=>version===menuVersion&&active===scene&&pair===saved&&source?.id===scene.photo&&
      !dirty&&!stale&&!rendering&&shownVersion===editVersion&&permitted();
    if(!current())return;
    let data;
    try{data=await gallery.request('/tailoring/'+encodeURIComponent(pair.id))}
    catch{return} // An unavailable wardrobe must not prevent a call.
    if(!current()||data?.revision!==pair.revision||!Array.isArray(data.choices))return;
    const available=new Set(gallery.fullPhotos().map(p=>p.id));
    const choices=data.choices.filter(c=>slots.includes(c?.slot)&&available.has(c.photo)&&
      c.photo!==scene.photo&&typeof c.label==='string'&&c.label.trim());
    if(!choices.length)return;
    const label=document.createElement('label'),menu=document.createElement('select');
    label.append('Saved photo outfits',menu);
    menu.id='photoWardrobe';
    menu.add(new Option('Choose an outfit…',''));
    menu.options[0].disabled=true;
    choices.forEach((c,i)=>menu.add(new Option(scene.slots[c.slot].name+' · '+c.label,String(i))));
    menu.selectedIndex=0;
    menu.onchange=async()=>{
      const choice=choices[menu.value];
      menu.value='';
      if(!choice||menu.disabled||panel.hidden||!current())return;
      const target=outfitTarget(choice.slot);
      if(!target){status('Finish the current scene change first.',true);return}
      const photo=gallery.fullPhotos().find(p=>p.id===choice.photo);
      if(!photo){refreshPhotoMenu();status('That photo is no longer available.',true);return}
      menu.disabled=true;
      window.makeover?.clearQueue?.();
      if(window.makeover?.proposal?.()?.target)window.makeover.clear();
      const progress=message=>{
        if(!current())return;
        photoMenu.progress=message;
        window.makeover?.wardrobeProgress?.(message);
      };
      try{
        await applyPhoto(target,photo,{current,progress});
        if(saved?.id===pair.id&&active?.photo===choice.photo)
          window.makeover?.wardrobeProgress?.(target.name+'’s saved outfit applied. No image charge.',true);
      }catch(e){
        if(!current())return;
        const message=e instanceof TypeError?'Connection lost. Reopen the couple to check the photo.':e.message;
        status(message,true);
        window.makeover?.wardrobeError?.(message);
        menu.disabled=false;
      }
    };
    photoMenu={label,choices};
    panel.append(label);
  }
  async function applyChange(target,photo,replace,{current=()=>true,progress=()=>{}}={}){
    if(busy||saving)throw Error('Finish the current scene change first.');
    const id=photo===null?'':photo?.id;
    let request=outfitVersion,nextPhoto;
    function verify(){
      if(request!==outfitVersion||!outfitCurrent(target)||!current())
        throw Error('The scene or request changed. No new outfit was applied.');
      if(replace){
        const photos=gallery.fullPhotos();
        nextPhoto=photos.find(p=>p.id===id);
        if(!nextPhoto||!id||id===target.photoId||!photos.some(p=>p.id===target.photoId))
          throw Error('Choose a new private edit of the active photo.');
      }else if(photo!==null&&!gallery.looksForStudio().some(p=>p.type==='outfit'&&p.id===id))
        throw Error('That outfit is no longer available.');
    }
    verify();
    request=++outfitVersion;
    const {name,slot}=target;
    const wardrobe=replace?'':id;
    const people=active.slots.map((s,i)=>i===slot?{...s,wardrobe,tint:''}:s);
    const scene={...active,photo:replace?id:target.photoId,slots:people};
    progress(replace?'Loading the edited photo for '+name+'…':
      id?'Fitting the outfit on '+name+'…':'Restoring the original outfit on '+name+'…');
    // Prepare off-screen while the existing scene keeps talking. Recheck the
    // request after loading and before touching the saved pair or shown frame.
    const commit=replace?await fullframe.preparePhoto(target.photoId,nextPhoto,people,slot):
      await fullframe.prepareOutfit(slot,people[slot]);
    verify();
    if(busy||saving)throw Error('Finish the current scene change first.');
    const version=epoch;
    try{
      let result=null;
      if(saved){
        saving=busy=$('fullInputs').disabled=true;check();
        progress('Saving '+name+'’s outfit…');
        verify();
        result=await gallery.request('/couples',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({action:'edit',id:saved.id,revision:saved.revision,name:saved.name,scene})});
        verify();
        if(result.item?.id!==saved.id||result.item.revision!==saved.revision+1||result.item.scene?.photo!==scene.photo)
          throw Error('This couple changed. Reopen the latest version.');
      }
      const pic=commit();
      if(result)saved=result.item;
      if(replace){
        source=nextPhoto;
        $('fullMap').style.setProperty('--photo-ratio',pic.naturalWidth/pic.naturalHeight);
        // Reuse the already decoded private photo in the editor. Avoid a
        // second download through the authenticated, no-store image route.
        const old=$('fullImage');
        pic.id=old.id;pic.alt=old.alt;pic.draggable=false;
        old.replaceWith(pic);
      }
      displayed=people;active=scene;
      tints[slot]='';field('Tint',slot).value='#446681';
      refresh();field('Fit',slot).value=wardrobe;
      if(replace)$('fullPhoto').value=source.id;
      draw();
      if(result)window.makeover.savedCouples(result.items);
      status(name+'’s outfit changed.'+(result?' Saved in My avatars.':''));
      if(result)window.personas?.savedCouples?.(result.items);
      refreshPhotoMenu();
      return {name,saved:!!result};
    }finally{
      if(version===epoch){saving=busy=$('fullInputs').disabled=false;check()}
    }
  }
  function leave(){
    if(saving)return false;
    if(dirty&&pairMode&&!confirm('Discard unsaved couple edits?'))return false;
    exit();
    return true;
  }
  entry.onclick=()=>open(gallery.current());
  $('fullExit').onclick=banner.querySelector('button').onclick=leave;
  $('fullCollection').onclick=()=>{if(leave())$('avatars').click()};
  $('coupleName').oninput=edit;
  $('coupleSave').onclick=guarded(saveCouple);
  $('fullPhoto').onchange=()=>{
    if(pairMode)edit();
    select(gallery.fullPhotos().find(p=>p.id===$('fullPhoto').value),pairMode);
  };
  $('fullCount').onchange=()=>{
    detected=true;clearStage();defaults();
    $('fullRights').checked=false;check();
    status('Confirm permission for every person shown before using this scene.');
  };
  $('fullRights').onchange=()=>{
    if(!permitted())clearStage();
    check();
    if(permitted())guarded(detect)();
  };
  $('fullDetect').onclick=guarded(detect);
  $('fullUpload').onclick=()=>$('fullFile').click();
  $('fullFile').onchange=guarded(async version=>{
    const file=$('fullFile').files?.[0];$('fullFile').value='';
    if(!file)return;
    if(file.size>12*1024**2)throw Error('Choose an image up to 12 MiB.');
    status('Saving your photo privately…');
    const photo=await gallery.request('/library?'+new URLSearchParams({name:'Full body',type:'photo'}),{method:'POST',body:file});
    if(version!==epoch)return;
    gallery.photoUpdated(photo);refresh();
    if(pairMode)edit();
    select(photo,pairMode);
  });
  $('fullPreview').onclick=stageScene(false);
  $('fullActivate').onclick=stageScene(true);
  for(const i of slots){
    field('Tab',i).onclick=()=>{index=i;draw()};
    field('Persona',i).onchange=()=>{bindAvatar(i,true);edit()};
    field('Crop',i).onclick=guarded(version=>crop(i,version));
    field('Voice',i).onchange=()=>{customVoices[i]=field('Voice',i).value;edit()};
    field('Voice',i).onfocus=field('Name',i).onfocus=()=>{index=i;draw()};
    field('Tint',i).oninput=()=>{tints[i]=field('Tint',i).value;draw();edit()};
    field('Natural',i).onclick=()=>{tints[i]='';field('Tint',i).value='#446681';draw();edit()};
    field('Face',i).onchange=()=>{bindAvatar(i);edit()};
    for(const key of ['Fit','Name'])field(key,i).oninput=edit;
    field('Box',i).onkeydown=e=>{
      const dir={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
      if(!dir)return;
      e.preventDefault();index=i;
      const b=boxes[i],step=e.shiftKey?.02:.002;
      move(b.x+b.w/2+dir[0]*step,b.y+b.h/2+dir[1]*step);
    };
  }
  for (const [key,dimension] of [['Width','w'],['Height','h']]){
    $('full'+key).oninput=e=>{
      const b=boxes[index];
      const size={...b,[dimension]:Number(e.target.value)};
      move(b.x+b.w/2,b.y+b.h/2,size.w,size.h);
    };
  }
  const map=$('fullMap');
  let drag;
  function place(e){
    if(busy||!drag||drag.pointer!==e.pointerId)return;
    const r=map.getBoundingClientRect();
    move((e.clientX-r.left)/r.width+drag.dx,(e.clientY-r.top)/r.height+drag.dy);
  }
  map.onpointerdown=e=>{
    if(!e.isPrimary||e.button!==0||busy)return;
    const item=e.target.closest('button');
    if(item)index=item===field('Box',1)?1:0;
    const b=boxes[index],r=map.getBoundingClientRect();
    drag={pointer:e.pointerId,dx:item?b.x+b.w/2-(e.clientX-r.left)/r.width:0,
      dy:item?b.y+b.h/2-(e.clientY-r.top)/r.height:0};
    map.setPointerCapture(e.pointerId);place(e);
  };
  map.onpointermove=place;
  map.onlostpointercapture=()=>{drag=null};
  window.addEventListener('avatar-settings',refresh);
  window.ensemble={open,exit,leave,activeCouple:()=>active&&!dirty&&shownVersion===editVersion?saved?.id:null,sceneLabel:()=>banner.firstElementChild.textContent,
    cancelBusy:()=>busy,outfitTarget,outfitCurrent,applyOutfit,applyPhoto,revoke,refresh,speaker,couple,checkCouples,previewing:()=>preview||rendering,context:()=>active};
})();
