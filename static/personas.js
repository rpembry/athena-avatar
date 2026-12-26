// An account owns many identities. Its active tab sends one choice per turn.
// A face supplies motion only and may be reused by more than one identity.
(() => {
  'use strict';
  if (demoMode) return;
  const bar=document.createElement('div');
  bar.id='avatarBar';
  bar.innerHTML=`
    <label>Avatar<select id="avatarPicker" aria-label="Switch avatar" disabled></select></label>
    <button id="avatars" type="button" aria-haspopup="dialog">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2 20a7 7 0 0 1 14 0 M16 5q6 3 0 6 M17 14q5 1 5 6"/></svg>
      My avatars
    </button>`;
  $('appearances').before(bar);
  const modal=document.createElement('dialog');
  modal.className='ap-dialog';
  modal.id='avatarDialog';
  modal.setAttribute('aria-labelledby','avatarTitle');
  modal.innerHTML=`
    <form autocomplete="off">
      <div class="ap-top"><h2 id="avatarTitle">My avatars</h2>
        <button type="button" id="avatarClose" class="ap-close" aria-label="Close avatars">×</button>
      </div>
      <div class="ap-scroll">
        <fieldset id="avatarFields">
          <section id="avatarShelf">
            <div class="av-columns av-new">
              <button type="button" id="avatarNew" class="av-button">＋ New avatar</button>
              <button type="button" id="coupleNew" class="ap-save">＋ New couple</button>
            </div>
            <p class="av-note">Choose a couple to open both speakers together. Switching starts a new chat.</p>
            <input type="search" id="avatarSearch" placeholder="Find an avatar or couple…" aria-label="Find an avatar or couple" hidden>
            <div id="avatarList"></div>
            <section class="ap-section">
              <h3>Memories in this account</h3>
              <div class="av-head av-scope">
                <select id="avatarScope" aria-label="Memory scope">
                  <option value="individual">Individual · One journal per avatar</option>
                  <option value="shared">Shared · One journal for my avatars</option>
                </select>
                <button type="button" id="avatarScopeSave" class="av-button" disabled>Apply</button>
              </div>
              <p id="avatarScopeHint"></p>
              <p>Switching journals starts a fresh chat. Existing notes stay in their original journal.</p>
            </section>
          </section>
          <section id="avatarShare" hidden>
            <h3 id="avatarShareName"></h3>
            <p id="avatarShareDetails"></p>
            <p>Their copy is permanent. They can edit and reshare it, even if you later edit or archive yours. Your personality text, conversations, memories, history and settings stay private.</p>
            <label class="ap-label">Recipient’s sign-in email
              <input id="avatarRecipient" type="email" inputmode="email" autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="254" placeholder="Email of an existing user">
            </label>
            <label class="ap-toggle"><input type="checkbox" id="avatarConsent"><span id="avatarShareConsent"></span></label>
          </section>
          <section id="avatarEditor" hidden>
            <p id="avatarSource"></p>
            <label class="ap-label">Name<input id="avatarName" type="text" maxlength="48" placeholder="Enter a distinctive name"></label>
            <div class="av-columns">
              <label class="ap-label">Appearance<select id="avatarProfile"></select></label>
              <label class="ap-label">Voice<select id="avatarVoice"></select></label>
            </div>
            <p>To add a face, prepare a New look in Wardrobe. Choose it here once it’s ready.</p>
            <label class="ap-label">Personality<textarea id="avatarPersonality" rows="4" maxlength="1200" placeholder="Describe how this avatar thinks and speaks."></textarea></label>
            <label class="ap-toggle"><input type="checkbox" id="avatarMemory"> Use the selected journal and save notes and artifacts</label>
            <label class="ap-toggle"><input type="checkbox" id="avatarChanges"> Change appearance and surroundings</label>
            <label class="ap-toggle"><input type="checkbox" id="avatarManage"> Organize selected photos and update details</label>
            <section class="ap-section" id="avatarPast">
              <div class="av-head">
                <button type="button" class="av-button" id="avatarHistory" aria-expanded="false">Revision history</button>
                <button type="button" id="avatarArchive">Archive avatar</button>
              </div>
              <div id="avatarRevisions" hidden></div>
            </section>
          </section>
        </fieldset>
      </div>
      <div class="ap-bottom">
        <button type="button" id="avatarBack" hidden>Back</button>
        <p id="avatarNotice" role="status"></p>
        <button type="submit" class="ap-save" id="avatarSave" hidden>Save avatar</button>
      </div>
    </form>`;
  document.body.append(modal);
  const picker=$('avatarPicker'),list=$('avatarList'), editor=$('avatarEditor'), scope=$('avatarScope');
  const defaultFace={id:'avatar',name:'Avatar · Original',character:'avatar'};
  const prefs='avatar.lastAvatar';
  let data=null, couples=[], id='main', editing=null, sharing=null, dirty=false, saving=false, switching=false, epoch=0;
  const items=()=>data?.items||[];
  const find=key=>items().find(row=>row.id===key);
  const active=()=>id==='main'?null:id;
  const current=()=>active()?find(id):null;
  const faces=()=>[defaultFace,...gallery.readyFaces()];
  const available=()=>items().filter(p=>p.available&&!p.archived&&(p.profile==='avatar'||gallery.hasFace(p.profile)));
  const title=value=>value?value[0].toUpperCase()+value.slice(1):'';
  const message=s=>{$('avatarNotice').textContent=s||''};
  const warn=err=>modal.open?message(err.message):alertUser(err.message);
  const checkIdle=()=>{
    if(!loaded||!online)throw Error('Wait for Ready before opening an avatar.');
    if(phase!=='idle'||call||mic||turn||switching)
      throw Error('Finish the current turn and end the call first.');
  };
  function remember(key){
    try{if(key==='main')studioPrefs.removeItem(prefs);else studioPrefs.setItem(prefs,key)}catch{}
  }
  function clearChat(){
    preferences.clearJournal();
    if(online)$('reset').click();
  }
  function paintPicker(){
    picker.replaceChildren(...available().map(p=>new Option(p.name+(p.id==='main'?' · Main':''),p.id)));
    picker.value=id;
    picker.disabled=!data||switching;
    $('facePicker').disabled=!!active();
    $('facePicker').title=active()?'Edit this avatar in My avatars to change its face.':'';
    const row=current();
    if(row){
      $('identity').textContent=row.name;
      document.querySelector('#closet h1').textContent='Dress '+row.name;
    }
    voiceLabel();
  }
  function voiceLabel(){
    const people=window.ensemble?.context()?.slots;
    const names=people?people.map((s,i)=>title(s.voice||find(s.persona)?.voice||preferences.settings['voice'+(i+1)]||['cedar','marin'][i]))
      :[title(current()?.voice||find('main')?.voice||'marin')];
    $('voiceLabel').textContent='OpenAI '+names.join(' / ');
  }
  async function use(key,restore=false){
    const row=available().find(p=>p.id===key);
    if(!row)throw Error('Choose a visible avatar with a prepared face.');
    if(!restore)checkIdle();
    const face=faces().find(f=>f.id===row.profile);
    if(!face)throw Error('Select an available face for this avatar.');
    switching=picker.disabled=true;
    try{
      const ok=await gallery.activate(face,restore,row);
      if(!ok)throw Error('The avatar could not load. Try again between turns.');
      if(row.revision!==find(key)?.revision||!available().some(p=>p.id===key)){
        remember('main');location.reload();return false;
      }
      id=key;
      remember(id);
      if(!restore)clearChat();
      return true;
    }finally{
      switching=false;paintPicker();
    }
  }
  function scopeInfo(){
    const changed=scope.value!==data.scope;
    $('avatarScopeSave').disabled=!changed;
    $('avatarScopeHint').textContent=scope.value==='shared'
      ? 'Your avatars with memory enabled use one journal. Other users cannot see it.'
      : 'Each avatar with memory enabled uses its own notes.'
  }
  function element(tag,text,cls){
    const el=document.createElement(tag);
    if(text!==undefined)el.textContent=text;
    if(cls)el.className=cls;
    return el;
  }
  function renderRows(){
    const q=$('avatarSearch').value.trim().toLocaleLowerCase();
    const all=items();
    $('avatarSearch').hidden=all.length+couples.length<6&&!q;
    const rows=[],profiles=new Map(faces().map(f=>[f.id,f]));
    const eligible=new Set(available().map(p=>p.id));
    const matches=text=>text.toLocaleLowerCase().includes(q);
    function card(p,pair,caption,src){
      const row=element('article');
      row.dataset[pair?'couple':'avatar']=p.id;
      if(!pair&&p.id===id)row.className='av-current';
      const image=element('img');
      image.alt='';image.loading='lazy';
      if(src)image.src=studioPath(src);else image.hidden=true;
      const info=element('div');
      info.append(element('strong',p.name),element('small',caption));
      const actions=element('div',undefined,'av-actions');
      row.append(image,info,actions);
      rows.push(row);
      return (action,label,task)=>{
        const b=element('button',label,'av-button');
        b.type='button';b.dataset.action=action;
        b.setAttribute('aria-label',label+' '+p.name);
        b.onclick=()=>run(task);
        actions.append(b);
      };
    }
    for(const p of couples){
      const cast=p.scene?.slots||[];
      if(![p.name,...cast.map(s=>s.name)].some(matches))continue;
      const photo=p.available&&gallery.fullPhotos().find(f=>f.id===p.scene?.photo);
      const caption=photo?cast.map(s=>s.name+' · '+title(s.voice||find(s.persona)?.voice)).join('   /   '):p.available&&!loaded?'Loading the photo…':'Photo or face unavailable';
      const button=card(p,true,'Couple · '+caption,photo?.url);
      if(!photo)continue;
      if(!cast.some(s=>profiles.get(s.profile)?.shared||(s.wardrobe&&gallery.find(s.wardrobe)?.shared)))
        button('share','Share',()=>share(p,'couple'));
      for(const [action,label] of [['edit','Edit'],['use','Use']])button(action,label,async()=>{
        checkIdle();
        window.ensemble.couple(p,action==='use');
        modal.close();
      });
    }
    for(const p of all){
      if(!matches(p.name))continue;
      const face=profiles.get(p.profile);
      const state=p.archived?'Archived':!eligible.has(p.id)?'Choose a face':p.id===id?'Active':p.id==='main'?'Main':'';
      const button=card(p,false,[state,title(p.voice)].filter(Boolean).join(' · '),face&&(face.rest||'/back.jpg'));
      if(p.archived)button('restore','Restore',()=>save({action:'restore',id:p.id,revision:p.revision},'Avatar restored.'));
      else{
        if(eligible.has(p.id)&&!face?.shared)button('share','Share',()=>share(p,'persona'));
        if(p.id!=='main')button('edit','Edit',()=>edit(p));
        if(id!==p.id&&eligible.has(p.id))button('use','Use',async()=>{await use(p.id);modal.close()});
      }
    }
    list.replaceChildren(...rows.length?rows:[element('p','No matching avatars.')]);
  }
  function clearShare(){
    sharing=null;
    $('avatarShare').hidden=true;
    $('avatarRecipient').value='';
    $('avatarConsent').checked=false;
    $('avatarShareName').textContent='';
  }
  function share(row,kind){
    clearShare();
    const pair=kind==='couple';
    sharing={kind,id:row.id,revision:row.revision};
    dirty=false;message('');
    $('avatarTitle').textContent=pair?'Share couple':'Share avatar';
    $('avatarShelf').hidden=true;
    $('avatarShare').hidden=$('avatarSave').hidden=$('avatarBack').hidden=false;
    $('avatarShareName').textContent=row.name;
    $('avatarShareDetails').textContent=pair
      ? 'This user gets a private copy of the entire photo, both speakers’ names, voices, faces, animation data and selected outfit images.'
      : 'This user gets a private copy of the avatar’s name, voice, face and animation data.';
    $('avatarShareConsent').textContent=pair
      ? 'I have permission from everyone shown for this user to keep, animate and reshare these images.'
      : 'I have permission for this user to keep, animate and reshare this face.';
    $('avatarSave').textContent='Share a copy';
    modal.querySelector('.ap-scroll').scrollTop=0;
  }
  async function sendCopy(){
    const recipient=$('avatarRecipient'),email=recipient.value.trim();
    if(!email||!recipient.validity.valid)throw Error('Enter the sign-in email for another studio user.');
    if(!$('avatarConsent').checked)throw Error('Confirm permission before sharing this copy.');
    const payload={...sharing,email,confirm:true};
    message('Copying to '+email+'…');
    await gallery.request('/share',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    shelf();message('Shared a private copy with '+email+'. No email was sent.');
  }
  function shelf(){
    clearShare();editing=null;dirty=false;
    $('avatarTitle').textContent='My avatars';
    editor.hidden=$('avatarBack').hidden=$('avatarSave').hidden=true;
    $('avatarShelf').hidden=false;
    $('avatarSearch').value='';
    $('avatarName').value=$('avatarPersonality').value='';
    $('avatarRevisions').replaceChildren();
    scope.value=data.scope;scopeInfo();renderRows();message('');
    modal.querySelector('.ap-scroll').scrollTop=0;
  }
  function edit(row){
    editing=row||null;dirty=false;message('');
    $('avatarTitle').textContent=row?'Edit avatar':'New avatar';
    $('avatarSave').textContent=row?'Save avatar':'Create avatar';
    editor.hidden=$('avatarBack').hidden=$('avatarSave').hidden=false;
    $('avatarShelf').hidden=true;
    $('avatarSource').textContent=row?'From the main avatar · Revision '+row.revision+
      (row.id===id?' · Saving starts a new chat.':'')
      :'Start from the main avatar’s defaults. Private notes, chat and custom instructions stay with the original.';
    const values=row||data.defaults;
    $('avatarName').value=row?.name||'';
    $('avatarProfile').replaceChildren(...faces().map(f=>new Option(f.name+(f.shared?' · Shared':''),f.id)));
    $('avatarProfile').value=values.profile;
    $('avatarVoice').replaceChildren(...preferences.voices.map(v=>new Option(title(v),v)));
    $('avatarVoice').value=values.voice;
    $('avatarPersonality').value=values.personality;
    for(const k of ['memory','manage','changes'])$('avatar'+title(k)).checked=!!values[k];
    $('avatarPast').hidden=!row;
    $('avatarHistory').setAttribute('aria-expanded','false');
    $('avatarRevisions').hidden=true;
    $('avatarRevisions').replaceChildren();
    modal.querySelector('.ap-scroll').scrollTop=0;
    $('avatarName').focus();
  }
  function apply(payload){
    data=payload;
    paintPicker();
    window.ensemble?.refresh();
  }
  async function refresh(){
    if(saving||switching)return;
    const version=++epoch, before=current(), held=data?.scope;
    try{
      const [payload,pairs]=await Promise.all([gallery.request('/personas'),gallery.request('/couples')]);
      if(version!==epoch||saving||switching)return;
      couples=pairs.items;
      window.makeover.savedCouples(couples);
      apply(payload);
      window.ensemble?.checkCouples(couples);
      const invalid=active()&&!available().some(p=>p.id===id);
      const changed=before&&before.revision!==current()?.revision;
      const memoryChanged=held!=null&&held!==data.scope;
      if(invalid||changed||memoryChanged){
        if(invalid)remember('main');
        preferences.clearJournal();
        if(mic||call)releaseMic();
        if(turn)interrupt(null,true);
        // Re-open against a fresh account snapshot and discard old session state.
        location.reload();return;
      }
      if(modal.open){
        if(sharing){
          const source=(sharing.kind==='couple'?couples:items()).find(p=>p.id===sharing.id);
          if(!source?.available||source.revision!==sharing.revision){
            shelf();message('The selection changed. Check the latest version before sharing.');
          }
        }else if(editor.hidden)renderRows();
        else if(editing&&find(editing.id)?.revision!==editing.revision){
          shelf();message('The avatar changed elsewhere. Open its latest version to continue.');
        }
      }
    }catch(e){
      if(modal.open)message(e.message);
      if(!data)picker.disabled=true;
    }
  }
  async function restore(){
    let saved;
    try{saved=studioPrefs.getItem(prefs)}catch{}
    if(!saved||!data)return false;
    if(!available().some(p=>p.id===saved)){remember('main');return false}
    try{return await use(saved,true)}
    catch(e){warn(e);return false}
  }
  async function run(task){
    if(saving)return;
    saving=true;
    ++epoch;
    $('avatarFields').disabled=$('avatarSave').disabled=$('avatarClose').disabled=$('avatarBack').disabled=true;
    message('');
    try{await task()}
    catch(e){warn(e)}
    finally{
      saving=false;
      $('avatarFields').disabled=$('avatarSave').disabled=$('avatarClose').disabled=$('avatarBack').disabled=false;
      if(!editor.hidden&&!dirty&&modal.open)$('avatarName').focus();
      if(sharing&&modal.open&&!dirty)$('avatarRecipient').focus();
    }
  }
  async function save(body,note){
    checkIdle();
    const payload=await gallery.request('/personas',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    apply(payload);
    shelf();
    if(body.action==='memory')clearChat();
    if(body.id===id){
      try{await use(body.action==='archive'?'main':id);renderRows()}
      catch{remember('main');location.reload();return}
    }
    message(note);
  }
  const canDiscard=()=>!dirty||confirm('Discard unsaved avatar edits?');
  $('avatarClose').onclick=modal.oncancel=e=>{
    e.preventDefault();
    if(!saving&&canDiscard())modal.close();
  };
  $('avatarBack').onclick=()=>{if(!saving&&canDiscard())shelf()};
  modal.onclose=clearShare;
  $('avatarRecipient').oninput=()=>{
    dirty=true;
    $('avatarConsent').checked=false;
  };
  $('avatarNew').onclick=()=>edit(null);
  $('coupleNew').onclick=()=>run(async()=>{
    checkIdle();
    window.ensemble.couple();
    modal.close();
  });
  $('avatarSearch').oninput=renderRows;
  scope.onchange=scopeInfo;
  $('avatarScopeSave').onclick=()=>run(()=>save({action:'memory',scope:scope.value,generation:data.generation},'Memory setting saved.'));
  $('avatarArchive').onclick=()=>{
    if(editing&&confirm('Archive this avatar? Its history and memories will be kept. You can restore it here.'))
      run(()=>save({action:'archive',id:editing.id,revision:editing.revision},'Avatar archived.'));
  };
  $('avatarHistory').onclick=()=>run(async()=>{
    const out=$('avatarRevisions');
    if(!out.hidden){out.hidden=true;$('avatarHistory').setAttribute('aria-expanded','false');return}
    const history=await gallery.request('/personas/'+editing.id+'/history');
    $('avatarHistory').setAttribute('aria-expanded','true');
    out.hidden=false;out.replaceChildren();
    for(const p of history.items){
      const line=element('div');
      const options=['memory','changes','manage'].filter(k=>p[k]).map(k=>({manage:'Photo management',changes:'Appearance changes',memory:'Memories'})[k]);
      const when=typeof p.updated==='string'?new Date(p.updated).toLocaleString():'';
      const face=faces().find(f=>f.id===p.profile);
      line.append(element('strong','Revision '+p.revision+' · '+title(p.action)),
        element('small',[p.name,face?.name||'Face unavailable',title(p.voice),when].filter(Boolean).join(' · ')),
        element('small',options.join(' · ')||'All permissions off'),element('p',p.personality));
      out.append(line);
    }
  });
  editor.oninput=()=>dirty=true;
  modal.querySelector('form').onsubmit=e=>{
    e.preventDefault();
    if(saving)return;
    if(sharing){run(sendCopy);return}
    if(editor.hidden)return;
    const body={action:editing?'edit':'create',name:$('avatarName').value.trim(),profile:$('avatarProfile').value,
      personality:$('avatarPersonality').value.trim(),voice:$('avatarVoice').value};
    if(!body.name||!body.profile||!body.voice){message('Enter a name and choose a ready face and voice.');return}
    if(editing)Object.assign(body,{id:editing.id,revision:editing.revision});
    for(const key of ['memory','manage','changes'])body[key]=$('avatar'+title(key)).checked;
    run(()=>save(body,editing?'Avatar saved.':'Avatar created. Choose Use to start a new chat.'));
  };
  $('avatars').onclick=async()=>{
    await refresh();
    if(!data){alertUser('Could not reach your avatar collection. Please try again.');return}
    shelf();modal.showModal();
  };
  picker.onchange=async()=>{
    const key=picker.value;picker.value=id;
    if(key!==id)try{await use(key)}catch(e){warn(e)}
  };
  window.personas={active,current,available,refresh,restore,clearChat,voiceLabel};
})();
