// The first visit needs only this script and the authorized display names.
// Studio scripts, sockets, photographs and canvas work begin with a selection.
(() => {
  'use strict';
  const byId=id=>document.getElementById(id);
  const root=byId('chooser'),choose=byId('launchChoose'),back=byId('launchBack');
  const wait=byId('launchWait'),label=byId('launchName'),detail=byId('launchStep');
  const filter=byId('launchFilter'),list=byId('launchRows');
  const scope=document.querySelector('meta[name="studio-scope"]').content;
  const demo=document.querySelector('meta[name="studio-mode"]').content==='demo';
  const memory=scope+'.avatar.currentView',prior=scope+'.avatar.activeCouple';
  const reload=performance.getEntriesByType('navigation')[0]?.type==='reload';
  let opening=false,serial=0,timer,choices=[];
  function remember(key){
    if(demo)return;
    try{
      if(key)sessionStorage.setItem(memory,key);
      else {sessionStorage.removeItem(memory);sessionStorage.removeItem(prior)}
    }catch{}
  }
  function restart(){remember('');location.reload()}
  back.onclick=restart;
  function fail(text){
    clearInterval(timer);remember('');
    choose.hidden=byId('launchSpinner').hidden=true;
    wait.hidden=back.hidden=false;
    label.textContent=text;detail.textContent='';
    back.textContent=demo?'Try again':'Back to choices';
  }
  function controls(){
    const bundle=byId('studioImports').content;
    return Promise.all([...bundle.querySelectorAll('link,script')].map(source=>new Promise((resolve,reject)=>{
      const element=document.createElement(source.localName);
      element.onload=resolve;element.onerror=reject;
      if(source.localName==='script'){
        element.async=false;element.src=source.getAttribute('src');
      }else{
        element.rel='stylesheet';element.href=source.getAttribute('href');
      }
      document.head.appendChild(element);
    })));
  }
  async function open(row){
    if(opening)return;
    opening=true;
    choose.hidden=true;wait.hidden=false;back.hidden=demo;
    label.textContent='Opening '+row.name+'…';
    const start=performance.now();
    let stage='Preparing controls';
    function progress(text){
      if(text)stage=text;
      const seconds=Math.floor((performance.now()-start)/1000);
      detail.textContent=stage+(seconds?' · '+seconds+'s':'');
    }
    progress();timer=setInterval(progress,1000);
    try{
      await controls();
      progress('Connecting to the studio');
      await window.openStudio(row.key,progress);
      clearInterval(timer);
      remember(row.key);
      root.hidden=true;
      document.querySelector('main').hidden=false;
      document.body.hidden=document.hidden;
      window.scrollTo(0,0);
      byId('avatarPicker')?.focus({preventScroll:true});
      choices=[];list.replaceChildren();filter.value='';label.textContent='';
      performance.mark('studio-ready');
    }catch{
      fail('Couldn’t open this selection.');
    }
  }
  function render(){
    list.replaceChildren();
    const q=filter.value.trim().toLocaleLowerCase();
    const shown=choices.filter(row=>(row.name+' '+row.detail).toLocaleLowerCase().includes(q));
    if(!shown.length){list.textContent='No matching avatars.';return}
    for(const group of new Set(shown.map(r=>r.group))){
      const h=document.createElement('h2'),box=document.createElement('div');
      h.textContent=group;box.className='launchGroup';
      for(const row of shown.filter(r=>r.group===group)){
        const b=document.createElement('button'),icon=document.createElement('span');
        const name=document.createElement('span'),sub=document.createElement('small');
        b.type='button';b.className='launchItem';b.dataset.key=row.key;
        b.setAttribute('aria-label','Open '+row.name+' · '+row.detail);
        icon.className='monogram'+(row.key.startsWith('couple:')?' pair':row.key.startsWith('face:')?' face':'');
        icon.setAttribute('aria-hidden','true');
        icon.textContent=row.name.split(/\s*&\s*/).slice(0,2).map(part=>Array.from(part)[0]).join('').toUpperCase();
        name.textContent=row.name;
        sub.textContent=row.key==='main'?'Main avatar · '+row.detail:row.detail;
        name.append(sub);b.append(icon,name);b.onclick=()=>open(row);box.append(b);
      }
      list.append(h,box);
    }
  }
  async function findChoices(){
    const run=++serial;
    try{
      const response=await fetch('/s/'+scope+'/chooser',{cache:'no-store',redirect:'error'});
      if(!response.ok)throw Error();
      const data=await response.json();
      if(run!==serial||opening||document.hidden)return;
      choices=data.items;
      if(!Array.isArray(choices)||!choices.length)throw Error();
      let saved;
      if(reload){
        try{
          const pair=sessionStorage.getItem(prior);
          saved=pair?'couple:'+pair:sessionStorage.getItem(memory);
        }catch{}
      }
      const resume=saved&&choices.find(p=>p.key===saved);
      if(resume){open(resume);return}
      remember('');
      filter.hidden=choices.length<7;
      render();wait.hidden=true;choose.hidden=false;
      performance.mark('chooser-ready');
    }catch{if(run===serial)fail('Couldn’t load your choices.')}
  }
  window.studioStart={remember,restart};
  window.addEventListener('pageshow',e=>{if(e.persisted&&!root.hidden)location.reload()});
  filter.oninput=render;
  choose.hidden=true;
  document.body.hidden=document.hidden;
  document.addEventListener('visibilitychange',()=>{
    if(root.hidden)return;
    if(document.hidden){document.body.hidden=true;++serial;return}
    if(opening){
      if(!window.openStudio)location.reload();
      return;
    }
    list.replaceChildren();choose.hidden=true;wait.hidden=false;
    document.body.hidden=false;findChoices();
  });
  if(demo){
    byId('launchDemo').hidden=true;
    open({key:'main',name:'Demo'});
  }else if(!document.hidden)findChoices();
})();
