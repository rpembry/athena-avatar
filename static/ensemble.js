/* A transient, account-scoped scene. Consent and draft settings never enter browser storage. */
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
  const slotMarkup=[0,1].map(i=>`
    <section class="fullSlot" id="fullSlot${i+1}" aria-label="Model ${i+1}">
      <label>Avatar<select id="fullPersona${i+1}"></select></label>
      <div class="fullPair">
        <label>Speaker name<input type="text" id="fullName${i+1}" maxlength="48" autocomplete="off" value="Model ${i+1}"></label>
        <label>Ready face<select id="fullFace${i+1}"></select></label>
      </div>
      <div class="fullRow">
        <button type="button" id="fullCrop${i+1}">Prepare face</button>
        <button type="button" id="fullVoice${i+1}" title="Change voices in Settings"></button>
      </div>
      <label>Outfit overlay<select id="fullFit${i+1}"></select></label>
      <div class="fullRow">
        <label class="fullTint">Fabric tint<input type="color" value="#446681" id="fullTint${i+1}"></label>
        <button type="button" id="fullNatural${i+1}">Original color</button>
      </div>
    </section>`).join('');
  root.innerHTML=`
    <div class="fullRow fullHeading"><h2>Full body</h2><button type="button" id="fullExit">Exit</button></div>
    <p>Use a full-length photo of one or two adults facing the camera. The bodies stay still while the faces speak.</p>
    <fieldset id="fullInputs">
      <div class="fullRow">
        <label>Private photo<select id="fullPhoto"></select></label>
        <button type="button" id="fullUpload">Upload</button>
        <input type="file" hidden id="fullFile" accept="image/png,image/jpeg,image/webp">
      </div>
      <p class="fullHint">Uploads go to your private Photos without automatic analysis.</p>
      <div id="fullSetup" hidden>
        <div class="fullRow">
          <label>People<select id="fullCount"><option value="1">One</option><option value="2">Two</option></select></label>
          <button type="button" id="fullDetect">Find faces</button>
        </div>
        <label class="fullCheck"><input type="checkbox" id="fullRights">I have permission from every person shown to use and animate this photo. All are fully clothed adults and none are public figures.</label>
        <div class="fullTabs">
          <button type="button" id="fullTab1">Model 1</button>
          <button type="button" id="fullTab2" hidden>Model 2</button>
        </div>
        <div id="fullMap">
          <img id="fullImage" alt="Place the numbered boxes tightly around the faces" draggable="false">
          <button type="button" id="fullBox1" aria-label="Place face 1"><span>1</span></button>
          <button type="button" id="fullBox2" aria-label="Place face 2"><span>2</span></button>
        </div>
        <p class="fullHint">Drag a box or tap a face. Use arrow keys for fine adjustments.</p>
        <div class="fullPair fullSizes">
          <label>Width<input type="range" min=".02" max=".65" step=".001" id="fullWidth"></label>
          <label>Height<input type="range" min=".02" max=".65" step=".001" id="fullHeight"></label>
        </div>
        ${slotMarkup}
        <p class="fullHint">For a full outfit, use a single-person, full-length reference in the same pose. Close-ups preview the top only. Fit is approximate.</p>
        <div class="fullPair fullActions">
          <button type="button" id="fullPreview">Preview scene</button>
          <button type="button" id="fullActivate">Use scene</button>
        </div>
      </div>
    </fieldset>
    <p id="fullStatus" role="status" aria-live="polite"></p>`;
  const count=()=>Number($('fullCount').value);
  const number=i=>i+1;
  const field=(key,i)=>$('full'+key+number(i));
  const slots=[0,1];
  const boxes=[],tints=['',''];
  let source=null, index=0, active=null, preview=false, displayed=[], rendering=false, busy=false, epoch=0, detected=false;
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
    const voice=row?.voice||preferences.settings['voice'+number(i)]||['cedar','marin'][i];
    field('Voice',i).disabled=!!row;
    field('Voice',i).title=row?'Uses this avatar’s saved voice':'Change voices in Settings';
    field('Voice',i).textContent=voice[0].toUpperCase()+voice.slice(1)+(row?' · Saved voice':' voice ↗');
  }
  function refresh(){
    if(root.hidden)return;
    const photos=gallery.fullPhotos();
    const profiles=gallery.readyFaces();
    const outfits=gallery.looksForStudio().filter(p=>p.type==='outfit');
    const choice=p=>[p.id,p.name+(p.shared?' · Shared':'')];
    if(source&&!photos.some(p=>p.id===source.id)){revoke(source.id);return}
    for(const s of displayed){
      if(s.persona&&!avatarOptions().some(p=>p.id===s.persona&&p.profile===s.profile&&p.name===s.name)){revoke(s.persona);return}
      if(s.profile&&s.profile!=='avatar'&&!profiles.some(f=>f.id===s.profile)){revoke(s.profile);return}
      if(s.wardrobe&&!outfits.some(p=>p.id===s.wardrobe)){revoke(s.wardrobe);return}
    }
    list($('fullPhoto'),[['','Choose a photo'],...photos.map(p=>[p.id,p.name+' · '+p.folder])]);
    for(const i of slots){
      list(field('Face',i),[['','Static preview'],['avatar','Avatar'],...profiles.map(choice)]);
      list(field('Fit',i),[['','As photographed'],...outfits.map(choice)]);
      const old=field('Persona',i).value;
      list(field('Persona',i),[['','Custom speaker'],...avatarOptions().map(choice)]);
      bindAvatar(i,old!==field('Persona',i).value);
    }
    check();
  }
  function check(){
    $('fullSetup').hidden=!source;
    $('fullDetect').disabled=!permitted();
    $('fullPreview').disabled=!permitted();
    $('fullActivate').disabled=!permitted();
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
      field('Tab',i).hidden=i>=count();
      field('Tab',i).setAttribute('aria-pressed',String(i===index));
      field('Slot',i).hidden=i!==index;
      field('Natural',i).disabled=!tints[i];
    }
    const b=boxes[index];
    if(b){$('fullWidth').value=b.w;$('fullHeight').value=b.h}
  }
  function edit(){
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
    if(!active&&!preview&&!rendering)return;
    rendering=false;
    if(turn||call||mic)endMic();
    speaker(null);active=null;preview=false;displayed=[];
    banner.hidden=true;banner.firstElementChild.textContent='';
    document.body.classList.remove('fullView','fullDraft');
    void fullframe.exit().catch(()=>alertUser('Reload the studio to restore the original view.'));
  }
  function select(photo){
    clearStage();
    source=photo||null;
    $('fullRights').checked=false;
    $('fullPhoto').value=source?.id||'';
    $('fullCount').value='1';
    detected=false;
    for(const i of slots){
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
    check();status(source?'Confirm permission, then find faces or place the boxes manually.':'');
  }
  function open(photo,pair=false){
    if(!loaded||!window.fullframe){alertUser('Wait until the studio is ready.');return}
    if(busy){alertUser('Wait for the current photo to finish loading.');return false}
    if(pair&&(!photo||!gallery.fullPhotos().some(p=>p.id===photo.id))){
      alertUser('Choose an available private photo first.');return false;
    }
    root.hidden=false;panel('ward');refresh();
    if(pair){
      select(photo);
      $('fullCount').value='2';detected=true;defaults();check();
      status('Confirm permission for both people. Then check each box and prepare the faces separately.');
    }else if(photo&&gallery.fullPhotos().some(p=>p.id===photo.id)&&photo.id!==source?.id)select(photo);
    if(source&&makeover.proposal()?.photo?.id===source.id)makeover.clear();
    root.scrollIntoView({block:'start',behavior:'smooth'});
    return true;
  }
  function exit(){
    ++epoch;busy=$('fullInputs').disabled=false;
    select(null);
    root.hidden=true;
    for(const node of root.querySelectorAll('select:not(#fullCount)'))node.replaceChildren();
  }
  function revoke(id){
    if(root.hidden)return;
    if(source?.id!==id&&!displayed.some(s=>s.profile===id||s.wardrobe===id||s.persona===id)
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
    index=0;found.forEach((b,i)=>{boxes[i]={x:b.x,y:b.y,w:b.w,h:b.h}});
    draw();status('Check each box and choose a ready face, or prepare one from the photo.');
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
    status('Review the crop for Model '+number(i)+'. Prepare each face separately. Choose the completed looks under Ready face.');
  }
  function snapshot(animate){
    const people=slots.slice(0,count()).map(i=>({
      ...(field('Persona',i).value?{persona:field('Persona',i).value}:{}),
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
    if(animate&&people.some(s=>!s.profile))throw Error('Choose a ready face for each model before starting the scene.');
    return people;
  }
  function stageScene(animate){
    return guarded(async version=>{
      if(!permitted())return;
      if(phase!=='idle'||turn||mic)throw Error('Finish the current turn and end the call before changing scenes.');
      const people=snapshot(animate);
      rendering=true;status('Loading the scene…');
      try{
        if(animate)await fullframe.activate(source,people);
        else await fullframe.preview(source,people);
      }catch(e){if(version===epoch)clearStage();throw e}
      if(version!==epoch)return;
      rendering=false;displayed=people;
      active=animate?{photo:source.id,slots:people,confirm:true}:null;preview=!animate;
      document.body.classList.add('fullView');
      document.body.classList.toggle('fullDraft',preview);
      banner.hidden=false;
      banner.firstElementChild.textContent=(preview?'Preview · ':'')+people.map(s=>s.name).join(' & ');
      status(animate?'Scene active. Preview alternates speakers using the same configured recording. Start a call to hear the selected voices.':'Preview only. Choose a ready face for each model and use the scene.');
      if(matchMedia('(max-width:950px)').matches)$('studio').scrollIntoView({behavior:'smooth',block:'start'});
    });
  }
  entry.onclick=()=>open(gallery.current());
  $('fullExit').onclick=banner.querySelector('button').onclick=exit;
  $('fullPhoto').onchange=()=>select(gallery.fullPhotos().find(p=>p.id===$('fullPhoto').value));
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
    gallery.photoUpdated(photo);refresh();select(photo);
  });
  $('fullPreview').onclick=stageScene(false);
  $('fullActivate').onclick=stageScene(true);
  for(const i of slots){
    field('Tab',i).onclick=()=>{index=i;draw()};
    field('Persona',i).onchange=()=>{bindAvatar(i,true);edit()};
    field('Crop',i).onclick=guarded(version=>crop(i,version));
    field('Voice',i).onclick=()=>$('preferences').click();
    field('Tint',i).oninput=()=>{tints[i]=field('Tint',i).value;draw();edit()};
    field('Natural',i).onclick=()=>{tints[i]='';field('Tint',i).value='#446681';draw();edit()};
    for(const key of ['Fit','Name','Face'])field(key,i).oninput=edit;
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
  window.ensemble={open,exit,revoke,refresh,speaker,previewing:()=>preview||rendering,context:()=>active};
})();
