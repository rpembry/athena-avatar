'use strict';
async function startWorld(key,progress){
  const W=1920,H=1080;
  function layer(){const c=document.createElement('canvas'); c.width=W;c.height=H;return c.getContext('2d')}
  const sky=layer(),body=layer(),cut=layer(),garment=layer(),jewels=layer();
  const headroom=340;
  jewels.canvas.height=H+headroom;
  jewels.translate(0,headroom);
  // The base template is a centered, upright portrait on a 1920 by 1080 canvas.
  // Adapt the scale and offsets to the licensed template pack.
  const m=new DOMMatrix([1.5,0,0,1.5,(W-512*1.5)/2,96]);
  const shelf=new Map();
  function asset(src){
    if(!shelf.has(src))shelf.set(src,image(src).catch(e=>{shelf.delete(src);throw e}));
    const entry=shelf.get(src);
    shelf.delete(src);shelf.set(src,entry);
    if(shelf.size>24)shelf.delete(shelf.keys().next().value);
    return entry;
  }

  const avatar={id:'avatar',character:'avatar',name:'Avatar',poses,resting,base,matrix:m,scale:new DOMMatrix()};
  let who=avatar,customScene=null,customFit=null,style={hat:'none',necklace:'none',scene:'window',color:'default',weather:demoMode?'clear':'live',time_of_day:'auto'},weatherData=null,refreshId=0;
  let nextUpload=null,toastTimer,selectedPhoto='',busy=false,reportPending=true;
  function notice(msg){clearTimeout(toastTimer);$('toast').textContent=msg;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,5000)}
  let pendant,hats,clothMask,soloReady=false,soloTask,weatherTimer;
  const usesStarter=()=>who===avatar&&!!avatar.base&&!window.ensemble?.context();
  async function starterFace(){
    if(!avatar.base){
      const [picture,maskA,first]=await Promise.all([asset('back.jpg'),asset('/matte/base/back'),starterMotion()]);
      const still=await createImageBitmap(first[0]);
      Object.assign(avatar,{base:picture,mask:maskA,poses:Array(6).fill(first),resting:still});
    }
    return avatar;
  }
  function scenery(){
    if(!soloTask)soloTask=outdoors().then(()=>{
      if(!demoMode&&!weatherTimer){
        weather();
        weatherTimer=setInterval(()=>{if(!document.hidden&&!inScene())weather()},600000);
      }
    }).catch(e=>{soloTask=null;throw e});
    return soloTask;
  }
  async function resumeSolo(){
    if(soloReady||busy||inScene()||!loaded)return;
    const release=window.personas?.loading('Avatar');
    try{
      if(!await activate(avatar,true))throw Error();
      window.gallery?.showPortrait();
    }catch{window.studioStart.restart()}
    finally{release?.()}
  }
  function cover(p,img){const s=Math.max(W/img.width,H/img.height);const w=img.width*s,h=img.height*s;p.drawImage(img,(W-w)/2,(H-h)/2,w,h)}
  const effects=makeWeatherEffects(W,H);
  let viewState=null;
  function updateBadge(){
    const real=style.weather==='live' && !customScene && style.scene==='window';
    const simulated=!!viewState?.simulated;
    $('wx').hidden=!(real||simulated);
    $('wx').dataset.mode=real?'live':'simulated';
    $('wxMode').hidden=!simulated;
    $('wxPlace').hidden=!real;
    $('wxPlace').textContent=weatherData ? weatherData.place.split(',')[0]+(weatherData.stale?' · saved':'') : 'ZIP settings';
    const liveLabel=weatherData ? (weatherData.temp_f==null?'':Math.round(weatherData.temp_f)+'°F  ')+weatherData.condition : (reportPending?'Checking weather…':'Weather offline');
    const label=simulated?[$('skyChoice').selectedOptions[0]?.textContent,$('dayChoice').value==='auto'?'':$('dayChoice').selectedOptions[0]?.textContent].filter(Boolean).join(' · '):'';
    $('wxTemp').textContent=real?liveLabel:label;
    $('wx').setAttribute('aria-label',(real?(weatherData?'Live weather '+liveLabel:liveLabel):'Simulated '+label)+'. Weather and ZIP code');
    $('conditionLabel').textContent=real?'Live weather · '+(weatherData?.zip||$('zip').value):simulated?'Simulated view':'Scene lighting';
    $('backLive').hidden=$('restoreWeather').hidden=real||demoMode;
    $('wxCurrent').textContent=real?'Live weather window':simulated?'Simulated view · '+label:'Scene lighting';
    $('wxReading').textContent=weatherData?'Local report · '+weatherData.place+' · '+liveLabel+(weatherData.wind_mph!=null?' · '+Math.round(weatherData.wind_mph)+' mph wind':''):'Local report unavailable';
  }
  async function outdoors(){
    const path=customScene?.url||style.scene+'.png',b=await asset(path);
    if(path!==(customScene?.url||style.scene+'.png'))return;
    const windowView=style.scene==='window' && !customScene;
    const real=windowView&&style.weather==='live';
    const sim=!['live','original'].includes(style.weather);
    const wx=real?weatherData:null;
    viewState=(wx||sim)?{
      sky:sim?style.weather:wx.sky,
      period:style.time_of_day!=='auto'?style.time_of_day:(weatherData?.is_day===false?'night':'day'),
      wind_mph:wx?.wind_mph??8,wind_deg:wx?.wind_deg??225,
      source:windowView?'window':'scene',simulated:sim
    }:null;
    sky.save();
    sky.fillStyle='#152536';sky.fillRect(0,0,W,H);
    sky.filter=windowView?'blur(3px)':'blur(2px)';
    cover(sky,b);sky.restore();
    if(viewState)effects.backdrop(sky,viewState.source,viewState);
    $('scene').value=customScene?.id||style.scene;
    $('skyChoice').querySelector('[value=original]').disabled=windowView;
    $('skyChoice').value=style.weather;
    $('dayChoice').value=style.time_of_day;
    updateBadge();
  }
  function precipitation(){if(viewState)effects.particles(pen,viewState)}
  async function changeView(p){
    const intent=++sceneChoice;
    const live=p.weather==='live';
    let baseScene=live?'window':p.scene||style.scene;
    let photo=live||p.scene?null:p.scene_id?await saved(p.scene_id,'scene'):customScene;
    if(p.scene_id && !live)baseScene='window';
    const fresh=!!(p.scene||p.scene_id);
    let weather=live?'live':(p.weather||(fresh?(!photo&&baseScene==='window'?'live':'original'):style.weather));
    let time=live||p.weather==='original'?'auto':p.time_of_day||(fresh?'auto':style.time_of_day);
    if(time!=='auto' && ['original','live'].includes(weather))weather='clear';
    if(!['original','live'].includes(weather)&&!photo)baseScene='window';
    if(weather==='original'&&!photo&&baseScene==='window')weather='live';
    if(demoMode && weather==='live')weather='clear';
    await asset(photo?.url||baseScene+'.png');
    if(intent!==sceneChoice || (photo && catalogItems.get(photo.id)?.type!=='scene'))throw Error('The scene changed.');
    customScene=photo;backdrop=true;
    Object.assign(style,{scene:baseScene,weather,time_of_day:time});
    await outdoors();
    if(intent!==sceneChoice)throw Error('New scene selected');
  }
  // Keep the complete source photograph separate from the close-up cache.
  // The registration matrix maps a 512px expression directly onto that photo.
  let camera='close',backdrop=false,fullClothes=null,frame=null;
  const frameKey=()=> 'avatar.camera.'+avatarKey+'.'+who.id;
  function syncCamera(){
    const ui=$('cameraFrame');
    if(!ui)return;
    const visible=who!==avatar&&!!frame&&!inScene();
    ui.hidden=!visible;
    ui.firstElementChild.textContent=who.full_body?'Full body':'Full photo';
    for(const b of ui.children)b.setAttribute('aria-pressed',String(visible&&camera===b.dataset.frame));
    stage.classList.toggle('wholePhoto',visible&&camera==='full');
    stage.style.setProperty('--photo-aspect',frame?String(frame.w/frame.h):'1');
    $('fullBody').textContent=visible?'Set up scene':'Full body';
    canvas.setAttribute('aria-label',visible&&camera==='full'?'Animated avatar in the full photo':'Animated conversational avatar');
  }
  function setCamera(mode,save=true){
    if(!frame||inScene()||busy||!['full','close'].includes(mode))return false;
    camera=mode;
    if(save)try{studioPrefs.setItem(frameKey(),mode)}catch{}
    syncCamera();
    // Repaint even if playback is paused. Do not replace a speaking frame.
    if(loaded&&!turn&&soloReady&&who.resting)drawResting();
    return true;
  }
  const originalTile=buttons[0].querySelector('.thumb');
  const starterTile=originalTile.style.backgroundImage;
  function configureCamera(requested){
    frame=null;fullClothes=null;camera='close';
    const photo=who!==avatar;
    buttons[0].querySelector('strong').textContent=photo?'Original':looks[0][1];
    buttons[0].querySelector('small').textContent=photo?'As photographed':looks[0][2];
    originalTile.style.backgroundImage=photo?'url('+studioPath('/profiles/'+who.id+'/thumb.jpg')+')':starterTile;
    originalTile.style.backgroundSize=photo?'contain':'';
    originalTile.style.backgroundRepeat=photo?'no-repeat':'';
    originalTile.style.backgroundPosition=photo?'center':looks[0][4];
    if(who!==avatar){
      const s=Math.min(W/who.width,H/who.height);
      const w=who.width*s,h=who.height*s,x=(W-w)/2,y=(H-h)/2;
      const photo=new DOMMatrix([s,0,0,s,x,y]);
      // Feather only the registered face. Keep hair, neck and background
      // from the original, even if the motion tile includes studio pixels.
      const [left,top,right,bottom]=who.box;
      const transform=new DOMMatrix(who.matrix),blend=document.createElement('canvas');
      blend.width=blend.height=512;
      const brush=blend.getContext('2d');
      brush.setTransform(transform.inverse());
      brush.translate((left+right)/2,(top+bottom)/2);
      brush.scale((right-left)*.62,(bottom-top)*.58);
      const fade=brush.createRadialGradient(0,0,0,0,0,1);
      fade.addColorStop(0,'#000');fade.addColorStop(.7,'#000');fade.addColorStop(1,'transparent');
      brush.fillStyle=fade;brush.fillRect(-1,-1,2,2);
      frame={x,y,w,h,blend,face:photo.multiply(transform),
             accessories:photo.multiply(who.scale.inverse()),cutout:null};
      let prior;
      try{prior=studioPrefs.getItem(frameKey())}catch{}
      camera=requested||(['full','close'].includes(prior)?prior:who.full_body?'full':'close');
      if(requested)try{studioPrefs.setItem(frameKey(),camera)}catch{}
    }
    syncCamera();
  }
  function paintPhoto(tile){
    const {x,y,w,h,face,accessories}=frame;
    if(backdrop){
      pen.drawImage(sky.canvas,0,0);precipitation();
      if(!frame.cutout){
        const ctx=layer();
        ctx.drawImage(who.base,x,y,w,h);
        ctx.globalCompositeOperation='destination-in';
        ctx.drawImage(who.mask,x,y,w,h);
        frame.cutout=ctx.canvas;
      }
      pen.drawImage(frame.cutout,0,0);
    }else{
      pen.fillStyle='#101614';pen.fillRect(0,0,W,H);
      pen.drawImage(who.base,x,y,w,h);
    }
    pen.save();pen.beginPath();pen.rect(x,y,w,h);pen.clip();
    const motion=tile.getContext('2d');
    motion.globalCompositeOperation='destination-in';
    motion.drawImage(frame.blend,0,0);
    pen.setTransform(face);pen.imageSmoothingQuality='high';
    pen.drawImage(tile,0,0);
    pen.resetTransform();
    if(fullClothes)pen.drawImage(fullClothes,0,0);
    pen.setTransform(accessories);
    if(!who.full_body)pen.drawImage(garment.canvas,0,0);
    pen.drawImage(jewels.canvas,0,-headroom);
    pen.restore();
  }
  function makeJewels(){
    const p=jewels;p.clearRect(0,-headroom,W,H+headroom);p.save();
    p.shadowColor='rgba(28,13,6,.68)';p.shadowBlur=4;p.shadowOffsetY=3;
    if(style.necklace==='pendant'){
      p.drawImage(pendant,848,738,323,317)
    }else if(style.necklace==='pearls'){
      for(let j=0;j<=32;j++){
        let n=(j-16)/16,x=1012+159*Math.sin(n*1.49),y=948-191*(1-Math.cos(n*1.49));
        let g=p.createRadialGradient(x-3,y-4,1,x,y,10);g.addColorStop(0,'white');g.addColorStop(.5,'#f1e9dc');g.addColorStop(1,'#948999');
        p.fillStyle=g;p.beginPath();p.arc(x,y,8,0,2*Math.PI);p.fill()
      }
    }
    p.restore();
    if(style.hat==='none')return;
    const [sx,sy,width,height,dx,dy,dw,dh,angle]={
      beret:[0,130,627,410,-396,-326,804,430,-.04],
      fedora:[627,120,627,405,-510,-452,1020,567,-.13],
      cowboy:[0,708,627,445,-565,-440,1130,558,-.11],
      crown:[628,700,626,410,-286,-239,570,306,-.15]
    }[style.hat];
    p.save();p.translate(945,207);p.rotate(angle);p.shadowColor='#1c0f09a1';p.shadowBlur=13;p.shadowOffsetY=9;p.drawImage(hats,sx,sy,width,height,dx,dy,dw,dh);p.restore();
  }
  async function wardrobe(){
    if(!who.base)return;
    const id=++refreshId;
    await Promise.all([
      style.necklace==='pendant'&&!pendant?asset('necklace.png').then(img=>pendant=img):null,
      style.hat!=='none'&&!hats?asset('hats.png').then(img=>hats=img):null,
      (customFit||selected||style.color!=='default')&&!clothMask?asset('neck.png').then(img=>clothMask=img):null
    ]);
    if(id!==refreshId)return;
    const flat=customFit?.garment==='flat';
    let shirt,opacity;
    if(customFit||selected){
      [shirt,opacity]=await Promise.all([
        customFit?asset(customFit.url):asset(looks[selected][3]+'.png'),
        flat?null:asset(customFit?'/matte/outfit/'+customFit.id:'/matte/base/'+looks[selected][3])
      ]);
      if(id!==refreshId)return;
    }
    let clothes=null;
    if(frame&&who.full_body&&(shirt||style.color!=='default')){
      clothes=await window.fullframe.soloLayer(who,frame,{
        wardrobe:customFit?.id||'',preset:!customFit&&shirt?[shirt,opacity]:null,
        tint:style.color==='default'?'':style.color
      });
      if(id!==refreshId)return;
    }
    fullClothes=clothes;
    const g=garment;
    g.clearRect(0,0,W,H);
    if(shirt||style.color!=='default'){
      g.save();
      if(flat){
        // All portrait faces and torsos are aligned to the same studio frame.
        // Put the garment's neckline at the collar, preserving PNG alpha,
        // the natural proportions of the print and the wearer's silhouette.
        const width=W*.86,height=width*shirt.naturalHeight/shirt.naturalWidth;
        g.imageSmoothingQuality='high';
        const collar=m.transformPoint({x:256,y:432});
        g.drawImage(shirt,collar.x-width/2,collar.y,width,height);
        g.globalCompositeOperation='destination-in';
        g.setTransform(who.scale);
        g.drawImage(who.mask,0,0,who.base.width,who.base.height);
        g.resetTransform();
      }else if(shirt){g.drawImage(shirt,0,0,W,H);g.globalCompositeOperation='destination-in';g.drawImage(opacity,0,0,W,H)}
      else {g.setTransform(who.scale);g.drawImage(who.base,0,0);g.globalCompositeOperation='destination-in';g.drawImage(who.mask,0,0,who.base.width,who.base.height);g.resetTransform()}
      if(style.color!=='default'){
        const px=g.getImageData(0,688,W,H-688),d=px.data;
        const c=style.color.slice(1).match(/../g).map(v=>parseInt(v,16));
        for(let i=0;i<d.length;i+=4){
          if(!d[i+3])continue;
          if(!shirt && i/4/W<58)continue;
          const lum=.24*d[i]+.62*d[i+1]+.14*d[i+2];
          if(!shirt && d[i]>d[i+2] && d[i]>d[i+1]+4)continue;
          if(customFit && !flat && d[i]>d[i+1]+18 && d[i+1]>d[i+2]+10 && d[i+2]>45 && d[i+1]/d[i]>.48)continue;
          const val=Math.pow(lum/([54,171,112,65][selected]),.8);
          for(let ch=0;ch<3;ch++)d[i+ch]=val*c[ch]+Math.max(0,lum-190)*.4;
        }
        g.putImageData(px,0,688);
      }
      g.globalCompositeOperation='destination-in';g.drawImage(clothMask,0,0,W,H);g.restore();
    }
    // Cache the cutout between changes. Only the aligned 512px face moves each frame.
    body.clearRect(0,0,W,H);
    body.save();body.setTransform(who.scale);body.drawImage(who.base,0,0);
    body.globalCompositeOperation='destination-in';
    body.drawImage(who.mask,0,0,who.base.width,who.base.height);
    body.restore();
    // The moving face tile and still torso overlap at the collar. Remove the
    // original shoulders from both layers before compositing a saved garment.
    function trimShirt(ctx,transform){
      ctx.save();ctx.setTransform(transform);
      ctx.globalCompositeOperation='destination-out';
      ctx.drawImage(clothMask,0,0,W,H);
      const shoulders=new Path2D('M0 717H826L849 761L854 1080H0Z M1920 717H1172L1160 760L1150 1080H1920Z');
      ctx.fill(shoulders);ctx.restore();
    }
    if(shirt&&!flat)trimShirt(body,new DOMMatrix());
    cut.canvas.width=512;cut.canvas.height=512;
    cut.save();cut.setTransform(m.inverse().multiply(who.scale));
    cut.drawImage(who.mask,0,0,who.base.width,who.base.height);cut.restore();
    if(shirt&&!flat)trimShirt(cut,m.inverse());
    makeJewels();
  }
  function paint(tile){
    if(window.fullframe.paint(tile,!!turn && turn.start!==null && phase==='speaking'))return;
    if(!soloReady){pen.clearRect(0,0,W,H);return}
    if(camera==='full'&&frame){
      paintPhoto(tile);
      return;
    }
    pen.drawImage(sky.canvas,0,0);precipitation();
    const ctx=tile.getContext('2d');
    ctx.globalCompositeOperation='destination-in';ctx.drawImage(cut.canvas,0,0);
    pen.save();const z={none:.929,crown:.879,beret:.847,fedora:.774,cowboy:.77}[style.hat];
    pen.translate(W*(1-z)/2,H*(1-z));pen.scale(z,z);
    pen.drawImage(body.canvas,0,0);
    pen.save();pen.transform(m.a,m.b,m.c,m.d,m.e,m.f);pen.imageSmoothingQuality='high';pen.drawImage(tile,0,0);pen.restore();
    pen.drawImage(garment.canvas,0,0);
    pen.drawImage(jewels.canvas,0,-headroom);pen.restore();
  }
  let faceRevision=0, avatarKey='main';
  function revoke(id,spoken) {
    for (const path of shelf.keys()) if(path.includes('/'+id+'/')||path.endsWith('/'+id)) shelf.delete(path);
    if (who.id!==id) return;
    ++faceRevision;
    // A spoken command for the same character has no reply frames to stop.
    // A withdrawn guest or a stale playing turn must not keep speaking.
    if (!spoken || who.character!=='avatar') {
      if (call||mic) releaseMic();
      if (online) interrupt(null,who.character!=='avatar');
    }
    ++idleEpoch;
    gesture=idleFrame=0;
    who.resting?.close();
    who=avatar;poses=who.poses;resting=who.resting;configureCamera();
    $('identity').textContent='Avatar studio';
    document.querySelector('#closet h1').textContent='Dress Avatar';
    document.title='Avatar · Avatar studio';
    try{studioPrefs.setItem('avatar.lastAppearance','avatar')}catch{}
    nextWardrobeChoice();
    customFit=null;selected=0;
    style.color='default';$('color').value='#20465c';highlightFits();
    soloReady=false;
    pen.clearRect(0,0,W,H);
    if(!inScene())void resumeSolo();
  }
  async function activate(p,restore=false,persona=null,requested=null){
    const revision=faceRevision;
    const same=(who.character||who.id)===(p.character||p.id);
    const available=()=>!turn && (restore&&!loaded || phase==='idle' && (!call||same) || same&&phase==='listening'&&call&&!heard);
    if(soloReady&&p.id===who.id&&!persona)return requested?setCamera(requested):true;
    if(!available()||busy){notice('Wait until the end of this turn. End the call to change personalities.');return false}
    busy=true;
    try{
      stopExtraMotion();
      const loadFace=async()=>{
        if(p.id==='avatar')return starterFace();
        const [photo,alpha,seq]=await Promise.all([asset(p.base),asset('/matte/portrait/'+p.id),readMotion(p.idle)]);
        const transform=new DOMMatrix(p.matrix);
        return {...p,base:photo,mask:alpha,scale:m.multiply(transform.inverse()),poses:Array(6).fill(seq),resting:await createImageBitmap(seq[0])};
      };
      const [face]=await Promise.all([loadFace(),scenery()]);
      if(revision!==faceRevision || (p.id!=='avatar'&&!window.gallery.hasFace(p.id)) || !available()){if(face!==avatar)face.resting.close();notice('A new turn started. Try the look again between replies.');return false}
      if(!same && online && !restore && !persona)interrupt(null,true);
      avatarKey=persona?.id||'main';
      idleEpoch++;gesture=0;idleFrame=0;
      if(who!==avatar)who.resting.close();
      soloReady=false;
      who=face;poses=who.poses;resting=who.resting;
      configureCamera(requested);
      $('identity').textContent=who===avatar?'Avatar studio':who.name;
      document.querySelector('#closet h1').textContent='Dress '+(who.character==='avatar'?'Avatar':who.name);
      document.title='Avatar · Avatar studio';
      nextWardrobeChoice();customFit=null;selected=0;style.color='default';$('color').value='#20465c';highlightFits();
      if(avatarKey==='main')try{studioPrefs.setItem('avatar.lastAppearance',who.id)}catch{}
      await wardrobe();await restoreFit();soloReady=true;if(!restore)notice((camera==='full'?'Full photo':'Close-up')+' · '+who.name);return true;
    }catch(e){notice('Could not load the portrait. Try it again.');return false}finally{busy=false}
  }
  // Photos owns the data. Wardrobe and Scene are views of the same stable records.
  let wardrobeChoice=0,sceneChoice=0,loadingOutfit=false;
  const inScene=()=>!!(window.ensemble?.context?.()||window.ensemble?.previewing?.());
  function outfitProgress(intent,message){
    if(intent!==wardrobeChoice||(!message&&!loadingOutfit))return;
    loadingOutfit=!!message;
    window.makeover?.wardrobeProgress?.(message);
  }
  function nextWardrobeChoice(){
    outfitProgress(wardrobeChoice,'');
    return ++wardrobeChoice;
  }
  const catalogItems=new Map(),fitList=$('fitList'),findFit=$('findFit');
  const shortName=p=>p.name.replace(/^Avatar (?:scene|outfit) · /i,'')||p.name;
  const preference=()=> 'avatar.lastOutfit.'+(avatarKey==='main'?'':avatarKey+'.')+who.id;
  function rememberFit(){
    try{
      if(customFit)studioPrefs.setItem(preference(),customFit.id);
      else studioPrefs.removeItem(preference());
    }catch{}
  }
  function highlightFits(){
    for(const [i,b] of buttons.entries())b.setAttribute('aria-pressed',!customFit && i===selected);
    for(const el of fitList.children)el.setAttribute('aria-pressed',el.dataset.fit===customFit?.id);
  }
  function showFits(){
    const items=[...catalogItems.values()].filter(p=>p.type==='outfit');
    $('savedFits').hidden=!items.length;
    $('fitCount').textContent=items.length;
    findFit.hidden=items.length<5;
    const q=findFit.hidden?'':findFit.value.trim().toLocaleLowerCase();
    const keepFocus=fitList.contains(document.activeElement)?document.activeElement.dataset.fit:null;
    const nodes=new Map([...fitList.children].map(n=>[n.dataset.fit,n]));
    const rows=[];
    for(const p of items){
      if(q && ![p.name,p.folder,...p.tags].join(' ').toLocaleLowerCase().includes(q))continue;
      let b=nodes.get(p.id);
      if(!b){
        b=document.createElement('button');b.type='button';b.dataset.fit=p.id;b.className='savedFit';
        const art=document.createElement('img');art.loading='lazy';art.decoding='async';art.alt='';gallery.deferImage(art,p.url);
        const label=document.createElement('span');
        const tick=document.createElement('i');tick.setAttribute('aria-hidden','true');tick.textContent='✓';
        const crop=document.createElement('div');crop.className='fabricCrop';
        if(p.garment==='flat'){
          Object.assign(art.style,{transform:'none',objectFit:'contain',objectPosition:'center'});
          crop.style.background='#bec9c5';
        }
        crop.append(art);b.append(crop,label,tick);
        b.onclick=async()=>{
          b.setAttribute('aria-busy','true');
          try{await wear(p.id)}catch{notice('Could not load that outfit. Choose it again to retry.')}
          finally{b.removeAttribute('aria-busy')}
        };
      }
      b.title=p.folder+' / '+p.name;
      b.querySelector('span').textContent=shortName(p)+(p.shared?' · Shared':'');
      b.setAttribute('aria-label','Wear '+shortName(p)+' from '+p.folder);
      rows.push(b);
    }
    const keep=new Set(rows);
    for(const node of nodes.values())if(!keep.has(node))gallery.forgetImages(node);
    fitList.replaceChildren(...rows);highlightFits();
    $('fitEmpty').hidden=!!rows.length;
    if(keepFocus)nodes.get(keepFocus)?.focus({preventScroll:true});
  }
  function catalog(records){
    catalogItems.clear();
    const names=new Map(),options=[];
    for(const p of records)if(p.status==='ready' && ['scene','outfit'].includes(p.type)){
      catalogItems.set(p.id,p);
      if(p.type==='scene')names.set(shortName(p),(names.get(shortName(p))||0)+1);
    }
    for(const p of catalogItems.values())if(p.type==='scene'){
      const name=shortName(p);
      options.push(new Option(name+(p.shared?' · Shared':names.get(name)>1?' · '+p.folder:''),p.id));
    }
    $('savedScenes').replaceChildren(...options);
    $('savedScenes').hidden=!options.length;
    if(customScene){
      const p=catalogItems.get(customScene.id);
      if(p?.type==='scene')customScene=p;
      else {++sceneChoice;customScene=null;sky.clearRect(0,0,W,H);style.scene='window';style.weather='live';style.time_of_day='auto';outdoors().catch(()=>notice('Please reload the window.'))}
    }
    $('scene').value=customScene?.id||style.scene;
    if(customFit){
      const p=catalogItems.get(customFit.id);
      if(p?.type==='outfit')customFit=p;
      else choose(selected);
    }
    showFits();
  }
  findFit.oninput=showFits;
  $('addFit').onclick=()=>window.gallery.addOutfit();
  async function saved(id,type){
    if(!/^[a-f0-9]{32}$/.test(id))throw Error('Unknown look');
    if(!catalogItems.has(id))await window.gallery.review();
    const p=catalogItems.get(id);
    if(p?.type!==type)throw Error('No longer in the library');
    return p;
  }
  async function wear(id,restore=false){
    if(inScene()||busy&&!restore)return false;
    const intent=nextWardrobeChoice();
    const current=()=>intent===wardrobeChoice&&!inScene();
    try{
      if(!restore)outfitProgress(intent,'Loading the outfit…');
      const p=await saved(id,'outfit');
      if(!current())return false;
      await Promise.all([asset(p.url),p.garment==='flat'?null:asset('/matte/outfit/'+id)]);
      if(!current()||catalogItems.get(id)?.type!=='outfit')return false;
      customFit=catalogItems.get(id);
      style.color='default';$('color').value='#20465c';
      await wardrobe();
      if(!current())return false;
      if(findFit.value){findFit.value='';showFits()}
      rememberFit();highlightFits();
      const row=fitList.querySelector('[aria-pressed=true]');
      if(row && (row.offsetTop<fitList.scrollTop || row.offsetTop+row.offsetHeight>fitList.scrollTop+fitList.clientHeight))fitList.scrollTop=row.offsetTop;
      return true;
    }finally{outfitProgress(intent,'')}
  }
  async function restoreFit(){
    let id;
    try{id=studioPrefs.getItem(preference())}catch{}
    if(id && catalogItems.get(id)?.type==='outfit'){
      try{await wear(id,true)}catch{notice('Your last outfit could not load. It is still saved.')}
    }
  }

  async function usePhoto(p){
    if(p.type==='scene'){await changeView({scene_id:p.id})}
    else if(p.type==='outfit'&&inScene()){
      const scene=window.ensemble?.context?.();
      if(!scene||scene.slots.length!==1){
        notice(scene?'Say who should wear this outfit, or choose it under that speaker’s outfit settings.':'Choose Use scene before applying an outfit.');
        return false;
      }
      const target=window.ensemble.outfitTarget(0);
      if(!target){notice('Finish your scene changes first.');return false}
      const intent=nextWardrobeChoice();
      try{
        await window.ensemble.applyOutfit(target,p,{
          current:()=>intent===wardrobeChoice,progress:msg=>outfitProgress(intent,msg)
        });
      }finally{outfitProgress(intent,'')}
    }
    else if(p.type==='outfit'){if(!await wear(p.id))return false}
    else return false;
    notice('Using '+p.name);return true
  }
  async function update(p,turnId=null){
    const check=()=>{if(turnId!==null&&turn?.id!==turnId)throw Error('Turn cancelled')};
    check();
    // Scene outfits require a pinned speaker. A generic look patch never
    // changes the hidden portrait or guesses which speaker was intended.
    if(inScene()&&(p.role||p.outfit_id||p.hat||p.necklace||p.color||p.appearance_id||
      (p.description&&p.design_kind!=='scene')))throw Error('Choose a speaker before changing outfits.');
    if(p.appearance_id && !window.makeover.queue(p.appearance_id))throw Error('Unavailable look');
    if(p.role&&looks.some(x=>x[0]===p.role))choose(looks.findIndex(x=>x[0]===p.role));
    if(p.outfit_id && !(await wear(p.outfit_id)))throw Error('Unavailable outfit');
    check();
    for(const key of ['hat','color','necklace'])if(p[key]){
      style[key]=p[key];$(key).value=p[key]==='default'?'#20465c':p[key]
    }
    if(p.scene||p.scene_id||p.weather||p.time_of_day)await changeView(p);
    check();
    if(p.description&&!window.makeover.draft(p.design_kind||'outfit',p.description))throw Error('Finish your current design first.');
    await wardrobe();
  }
  async function weather(zipCode){
    try{
      const r=await fetch(studioPath('/api/weather'),zipCode?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({zip:zipCode})}:{});
      const d=await r.json(); if(!d.ok)throw Error(d.error||'Weather unavailable.');
      $('zip').value=d.zip;weatherData=d;
      $('wxSource').textContent=d.source+' ↗';$('wxSource').href=d.source_url;
      $('wxStatus').textContent=(d.stale?'Last saved report · ':'')+(d.station?d.station+' · ':'')+d.age_minutes+' min ago';
      await outdoors();
    }catch(e){reportPending=false;$('wxStatus').textContent=e.message;updateBadge()}
  }
  let eventTimer=0;
  function announce(){
    if(!nextUpload||!call||!mic||!online)return;
    if(turn||phase!=='listening'||heard){eventTimer=setTimeout(announce,650);return}
    send('event',null);
  }
  window.studio={
    settings:()=>window.preferences.settings,
    activate,usePhoto,paint,notice,catalog,revoke,starterMotion,usesStarter,resumeSolo,syncCamera,setCamera,
    cancelChanges(){nextWardrobeChoice();++sceneChoice},
    select(id){selectedPhoto=id;nextUpload=null;if(socket?.readyState===1)socket.send(JSON.stringify({type:'selection',id}))},
    uploaded(p,fit){
      selectedPhoto=p.id;nextUpload={id:p.id,fit:fit||'ready',file:!p.caption&&!p.tags?.length};
      logMessage('Studio',p.name+' · '+(fit||'uploaded'),'note');
      clearTimeout(eventTimer);
      if(call)eventTimer=setTimeout(announce,800);
      else notice('Avatar will know about '+p.name+' on your next turn.');
    },
    context(mode){
      const currentPhoto=window.gallery?.context()||{};
      const isNew=nextUpload&&nextUpload.id===currentPhoto.photo;
      const obj={profile:who.id,character:who.character||who.id,...currentPhoto,appearance:{...style,role:looks[selected][0],custom_outfit:customFit?.name||'',outfit_id:customFit?.id||'',scene:customScene?.name||style.scene,scene_id:customScene?.id||''},
                 new:!!isNew,autofile:!!(isNew&&nextUpload.file),displayed:!!(currentPhoto.photo&&[customScene?.id,customFit?.id].includes(currentPhoto.photo))};
      if(isNew){obj.fit=nextUpload.fit;if(mode!=='sample')nextUpload=null}
      return obj;
    },
    role(){nextWardrobeChoice();customFit=null;style.color='default';$('color').value='#20465c';rememberFit();highlightFits();wardrobe().catch(()=>notice('Unable to change the outfit.'))},
    async message(m){
      if(m.type==='saved')notice('Saved · '+m.title);
      if(m.type==='photo'){window.gallery.photoUpdated(m.photo);notice('Filed · '+m.photo.folder+' / '+m.photo.name)}
      if(m.type==='look'){
        let ok=false;
        try{if(turn?.id===m.turn){await update(m.patch,m.turn);ok=turn?.id===m.turn}}catch(e){notice('Could not load the look.')}
        if(socket.readyState===1)socket.send(JSON.stringify({type:'look_ack',request:m.request,ok}))
      }
    }
  };
  $('wx').onclick=()=>$('weatherDialog').showModal();
  $('zipForm').onsubmit=async e=>{e.preventDefault();$('wxStatus').textContent='Checking…';await weather($('zip').value.trim())};
  function setView(p){return changeView(p).catch(()=>{notice('Unable to change the view.');outdoors()})}
  $('scene').onchange=()=>{const v=$('scene').value;return setView(catalogItems.has(v)?{scene_id:v}:{scene:v})};
  $('skyChoice').onchange=()=>setView({weather:$('skyChoice').value});
  $('dayChoice').onchange=()=>setView({time_of_day:$('dayChoice').value});
  $('backLive').onclick=$('restoreWeather').onclick=()=>setView({weather:'live'});
  for(const k of ['hat','necklace','color'])$(k).onchange=()=>update({[k]:$(k).value}).catch(()=>notice('Could not load this look.'));
  $('natural').onclick=()=>update({color:'default'});
  $('original').onclick=()=>update({role:'everyday',scene:'window',hat:'none',necklace:'none',color:'default'});
  if (demoMode) {
    progress('Preparing the demo');
    if(!await activate(avatar,true))throw Error('Demo unavailable.');
    return;
  }
  window.makeover.init();
  window.addEventListener('avatar-settings',()=>window.gallery?.review());
  progress('Checking your selection');
  await Promise.all([window.preferences.init(),window.gallery.init()]);
  if(!key.startsWith('couple:')){
    progress('Preparing the portrait and voice');
    await window.personas.restore(key);
  }
  setInterval(()=>{if(!document.hidden && tab==='ward')window.gallery.review()},45000);
}

// The photo is already on the canvas. Call backdrop once per change, then
// particles between the cached canvas and the avatar on each animation frame.
function makeWeatherEffects(W,H) {
  const w=W,h=H,tau=Math.PI*2;
  const panes=new Path2D();
  for(let i=0;i<3;i++)panes.rect(w*(.03+i*.32),0,w*.30,h*.88);
  // Fixed seed keeps cloud structure and drop placement continuous across refreshes.
  let seed=38189;
  function random(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296}
  const drops=Array.from({length:740},()=>[random(),random(),random(),random()*tau]);
  let clouds;
  function gradient(p,stops){
    const g=p.createLinearGradient(0,0,0,h);
    for(const [at,color] of stops)g.addColorStop(at,color);
    p.fillStyle=g;p.fillRect(0,0,w,h);
  }
  function glow(p,x,y,rx,ry,color){
    p.save();p.translate(x,y);p.scale(rx,ry);
    const g=p.createRadialGradient(0,0,0,0,0,1);
    g.addColorStop(0,color);g.addColorStop(1,color.slice(0,7)+'00');
    p.fillStyle=g;p.fillRect(-1,-1,2,2);p.restore();
  }
  // Build a small translucent layer once. Slow, broad banks sit above
  // narrow ones near the horizon. Never read pixels from the source photo.
  function cloudLayer(){
    if(clouds)return clouds;
    clouds=document.createElement('canvas');clouds.width=400;clouds.height=146;
    const p=clouds.getContext('2d');
    for(let i=0;i<115;i++){
      const x=random()*440-20,y=random()*119,r=(1.45-y/142)*(16+random()*47);
      glow(p,x,y,r*1.8,r*.53,i%3?'#ecf2ff37':'#27334c49');
    }
    p.globalCompositeOperation='destination-in';
    const fade=p.createLinearGradient(0,0,0,146);
    fade.addColorStop(0,'#fff0');fade.addColorStop(.25,'#fff');
    fade.addColorStop(.65,'#fff');fade.addColorStop(1,'#fff0');
    p.fillStyle=fade;p.fillRect(0,0,400,146);
    const edge=p.createLinearGradient(0,0,400,0);
    edge.addColorStop(0,'#fff0');edge.addColorStop(.13,'#fff');
    edge.addColorStop(.87,'#fff');edge.addColorStop(1,'#fff0');
    p.fillStyle=edge;p.fillRect(0,0,400,146);
    return clouds;
  }
  const cover={clear:0,partly:.28,cloudy:.72,snow:.62,rain:.8,storm:1,fog:.68};
  function backdrop(p,source,state){
    if(!state)return;
    const {sky,period}=state, amount=cover[sky]||0;
    const night=period==='night', sunset=period==='sunset', indoor=source==='window';
    if(!night&&!sunset&&!amount)return;
    p.save();p.scale(W/w,H/h);
    if(indoor){
      // The room receives some ambient light, but stays warmer than the view.
      p.fillStyle=night?'#21142559':sunset?'#c6652418':'rgba(40,48,62,'+(amount*.19)+')';
      p.fillRect(0,0,w,h);
    }
    const room=p;
    if(indoor){
      // Keep a soft boundary at the out-of-focus lamp, plants and window frames.
      const pane=document.createElement('canvas');
      pane.width=W;pane.height=H;
      p=pane.getContext('2d');p.drawImage(room.canvas,0,0);p.scale(W/w,H/h);
    }
    p.save();
    if(amount){
      p.globalCompositeOperation='saturation';
      p.globalAlpha=.81*amount;p.fillStyle='#808080';p.fillRect(0,0,w,h);
      p.globalCompositeOperation='source-over';
      p.globalAlpha=amount*(indoor?1:.78);
      gradient(p,[[0,'#4d5b6eff'],[.32,'#8a99aafa'],[.49,'#d0d6dcdb'],[.72,'#63748875'],[1,'#35425b68']]);
      p.globalAlpha=Math.min(.74,amount*1.7);
      p.drawImage(cloudLayer(),-w*.17,-h*.14,w*1.34,h*.74);
      p.globalAlpha=1;
    }
    if(sky==='storm'||sky==='rain'){
      gradient(p,[[0,sky==='storm'?'#0e192ddd':'#24334777'],[.52,'#27384c58'],[1,'#172c4796']]);
    }else if(sky==='fog'||sky==='snow'){
      p.globalAlpha=sky==='fog'?.95:.52;
      gradient(p,[[0,'#dce3e9a1'],[.43,'#e2e8ecfb'],[.55,'#e8edf1ec'],[.82,'#d8dfe4b0'],[1,'#cdd8e46f']]);
      p.globalAlpha=1;
    }
    if(night){
      gradient(p,[[0,'#050e23fa'],[.37,'#0e1d39ee'],[.5,'#213451dc'],[.63,'#122036eb'],[1,'#030c1ddc']]);
      if(indoor&&amount<.4){
        p.fillStyle='#d9e6ff';
        for(let i=0;i<68;i++){
          const [x,y,s]=drops[i];p.globalAlpha=(.16+.55*s)*(1-amount*2)*(1-y*.85);
          p.beginPath();p.arc(x*w,y*350,.38+s*.75,0,tau);p.fill();
        }
        p.globalAlpha=1;
      }
    }else if(sunset){
      gradient(p,[[0,'#482e61b6'],[.28,'#bf6c7b9e'],[.47,'#ffa35896'],[.58,'#cd553755'],[1,'#2c143682']]);
      p.globalAlpha=1-amount*.86;
      glow(p,1335,417,660,282,'#ffac4bb5');
      glow(p,1335,417,202,100,'#fff2bbb5');
    }
    p.restore();
    if(indoor){
      p.globalCompositeOperation='destination-in';
      p.filter='blur(8px)';p.fillStyle='#fff';p.fill(panes);
      room.drawImage(p.canvas,0,0,w,h);
      p.canvas.width=1;p.canvas.height=1;p=room;
    }
    if(indoor&&(night||sunset)){
      p.globalAlpha=night?.82:.4;
      glow(p,1518,594,236,193,'#ffb24f89');
      glow(p,1505,854,285,68,'#ffb65962');
    }
    p.restore();
  }
  const wrap=(v,n)=>v-n*Math.floor(v/n);
  function particles(p,state){
    if(!state)return;
    const {sky,source,period}=state, snow=sky==='snow', storm=sky==='storm';
    if(!snow&&!storm&&sky!=='rain'&&sky!=='fog')return;
    const t=performance.now()*.001, night=period==='night';
    // Wind bearings specify where the air comes from, looking north.
    const mph=Math.min(50,Math.max(0,+state.wind_mph||0));
    const wind=-Math.sin((+state.wind_deg||0)*tau/360)*mph;
    p.save();p.scale(W/w,H/h);
    if(source==='window')p.clip(panes);
    if(sky==='fog'||storm||sky==='rain'){
      p.globalAlpha=(night?.55:1)*(sky==='fog'?.32:storm?.2:.12);
      const x=wrap(t*wind*.7,w);
      // Same tile on both sides of the wrap, so drifting mist never pops.
      const y=344+Math.sin(t*.17)*9;
      p.drawImage(cloudLayer(),x-w,y,w,269);
      p.drawImage(cloudLayer(),x,y,w,269);
    }
    if(sky!=='fog'){
      p.strokeStyle=night?'#a5c8ef':'#e2f0ff';p.lineCap='round';
      p.fillStyle=night?'#d2e3ff':'#f9fcff';
      const count=storm?740:snow?435:352;
      for(let depth=0;depth<3;depth++){
        const scale=.59+depth*.47;
        p.globalAlpha=(night?.84:1)*(snow?.36+depth*.18:.17+depth*.072);
        p.lineWidth=scale;
        p.beginPath();
        const end=depth===0?count*.56:depth===1?count*.91:count;
        for(let i=Math.ceil(depth===0?0:depth===1?count*.56:count*.91);i<end;i++){
          const [a,b,c,phase]=drops[i];
          const vy=(snow?56:storm?995:780)*scale*(.72+.57*c);
          const vx=wind*scale*(snow?5:14)*(.9+c*.2);
          const y=wrap(b*(h+80)+t*vy,h+80)-40;
          const drift=snow?Math.sin(t*(.8+c)+phase)*13*scale:0;
          const x=wrap(a*(w+80)+t*vx+drift,w+80)-40;
          if(snow){
            const r=(.94+c*1.4)*scale;
            p.moveTo(x+r,y);p.arc(x,y,r,0,tau);
          }else{
            p.moveTo(x,y);p.lineTo(x+vx*.019,y+vy*.019);
          }
        }
        if(snow)p.fill();else p.stroke();
      }
    }
    p.restore();
  }
  return {backdrop,particles};
}
