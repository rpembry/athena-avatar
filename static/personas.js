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
            <div class="av-head"><div><h3>Your collection</h3><p>Switching avatars starts a new chat.</p></div>
              <button type="button" id="avatarNew" class="ap-save">＋ New avatar</button>
            </div>
            <input type="search" id="avatarSearch" placeholder="Find an avatar…" aria-label="Find an avatar" hidden>
            <div id="avatarList"></div>
            <section class="ap-section">
              <h3>Avatar memories</h3>
              <p>Choose which journal your avatars use. This applies only to your account.</p>
              <div class="av-head av-scope">
                <select id="avatarScope" aria-label="Memory scope">
                  <option value="individual">Individual · One journal per avatar</option>
                  <option value="shared">Shared · One journal for my avatars</option>
                </select>
                <button type="button" id="avatarScopeSave" class="av-button" disabled>Apply</button>
              </div>
              <p id="avatarScopeHint"></p>
              <p>Switching starts a fresh chat. Existing notes stay in their original journals. Switch back to see them again.</p>
            </section>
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
  let data=null, id='main', editing=null, dirty=false, saving=false, switching=false, epoch=0;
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
    if(!online||!loaded||phase!=='idle'||call||mic||turn||switching)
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
    $('voiceLabel').textContent='OpenAI '+title(row?.voice||find('main')?.voice||'marin');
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
      ? 'Avatars with memory enabled can use new notes in the shared journal. Individual notes stay separate.'
      : 'Each avatar with memory enabled uses only its own notes. The shared journal stays separate.';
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
    $('avatarSearch').hidden=all.length<6&&!q;
    const rows=[],profiles=new Map(faces().map(f=>[f.id,f]));
    const eligible=new Set(available().map(p=>p.id));
    for(const p of all){
      if(!p.name.toLocaleLowerCase().includes(q))continue;
      const row=element('article');
      row.dataset.avatar=p.id;
      if(p.id===id)row.className='av-current';
      const image=element('img'), face=profiles.get(p.profile);
      image.alt='';image.loading='lazy';
      if(face)image.src=studioPath(face.rest||'/back.jpg');
      else image.hidden=true;
      const info=element('div');
      const state=p.archived?'Archived':!eligible.has(p.id)?'Choose a face':p.id===id?'Active':p.id==='main'?'Main':'';
      info.append(element('strong',p.name),element('small',[state,title(p.voice)].filter(Boolean).join(' · ')));
      row.append(image,info);
      function button(action,label){
        const b=element('button',label,'av-button');
        b.type='button';b.dataset.action=action;
        b.setAttribute('aria-label',label+' '+p.name);
        b.onclick=()=>run(async()=>{
          if(action==='edit')return edit(p);
          if(action==='restore')return save({action,id:p.id,revision:p.revision},'Avatar restored.');
          await use(p.id);
          modal.close();
        });
        row.append(b);
      }
      if(p.archived)button('restore','Restore');
      else{
        if(p.id!=='main')button('edit','Edit');
        if(id!==p.id&&eligible.has(p.id))button('use','Use');
      }
      rows.push(row);
    }
    list.replaceChildren(...rows.length?rows:[element('p','No matching avatars.')]);
  }
  function shelf(){
    editing=null;dirty=false;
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
      const payload=await gallery.request('/personas');
      if(version!==epoch||saving||switching)return;
      apply(payload);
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
        if(editor.hidden)renderRows();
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
  $('avatarNew').onclick=()=>edit(null);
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
    if(editor.hidden||saving)return;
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
  window.personas={active,current,available,refresh,restore};
})();
