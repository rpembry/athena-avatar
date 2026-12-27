'use strict';
// The photo stays in its original aspect ratio. Only the speaker consumes
// the audio-driven face stream. Listeners use their own fitted idle sequence.
window.fullframe=(()=>{
  let current=null,revision=0,voice=null;
  const W=1920,H=1080;
  function surface(w=W,h=H){
    const c=document.createElement('canvas');c.width=w;c.height=h;
    const g=c.getContext('2d');g.imageSmoothingQuality='high';return g;
  }
  const soft=surface(512,512),tileLayer=surface(512,512);
  soft.translate(256,256);soft.scale(1,.99);
  const fade=soft.createRadialGradient(0,0,0,0,0,256);
  fade.addColorStop(0,'#000');fade.addColorStop(.74,'#000');
  fade.addColorStop(.91,'rgba(0,0,0,.55)');fade.addColorStop(1,'transparent');
  soft.fillStyle=fade;soft.fillRect(-256,-260,512,520);
  function close(s){s?.pic?.close?.();s?.alpha?.close();for(const p of s?.slots||[])p.last?.close()}
  function check(version){
    if(version!==revision)throw Error('The scene changed. Reopen the preview.');
  }
  function bounds(slot,rect) {
    return {x:rect.x+slot.x*rect.w,y:rect.y+slot.y*rect.h,w:slot.w*rect.w,h:slot.h*rect.h};
  }
  function fit(i,slots){
    const scale=Math.min(W/i.naturalWidth,H/i.naturalHeight);
    const w=i.naturalWidth*scale,h=i.naturalHeight*scale;
    const full={x:(W-w)/2,y:(H-h)/2,w,h};
    const needsMotion=slots.filter(s=>s.profile);
    if(!needsMotion.some(s=>s.w*w<12||s.h*h<16))return full;
    // A distant subject can have enough source detail but be reduced to a
    // few pixels on the stage. Frame both people together, preserving aspect
    // ratio, the stored face boxes, headroom and space for full-length bodies.
    const left=Math.max(0,Math.min(...slots.map(s=>s.x-2.5*s.w)));
    const right=Math.min(1,Math.max(...slots.map(s=>s.x+3.5*s.w)));
    const top=Math.max(0,Math.min(...slots.map(s=>s.y-s.h)));
    const bottom=Math.min(1,Math.max(...slots.map(s=>s.y+10*s.h)));
    const zoom=Math.min(3,1/scale,W/(w*(right-left)),H/(h*(bottom-top)));
    if(zoom<1||needsMotion.some(s=>s.w*w*zoom<12||s.h*h*zoom<16)){
      throw Error('There is too little room for facial motion. Try a closer scene photo with everyone in view, or select Photo only for a still preview.');
    }
    const place=(stage,size,center)=>size<=stage?(stage-size)/2:
      Math.min(0,Math.max(stage-size,stage/2-size*center));
    return {x:place(W,w*zoom,(left+right)/2),y:place(H,h*zoom,(top+bottom)/2),w:w*zoom,h:h*zoom};
  }
  function region(rect,people,i){
    const p=people[i],x=p.x+p.w/2;
    let left=Math.max(0,rect.x),right=Math.min(W,rect.x+rect.w);
    for(const q of people){
      if(q===p)continue;
      const mid=(x+q.x+q.w/2)/2;
      if(mid<x)left=Math.max(left,mid);else right=Math.min(right,mid);
    }
    return {left,right};
  }
  async function silhouette(id){
    const r=await fetch(studioPath('/body/matte'),{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({photo:id,confirm:true}),cache:'no-store'});
    if(!r.ok)throw Error('Could not separate the clothing. Try the original photo.');
    return createImageBitmap(await r.blob());
  }
  function tintFabric(g,tint,protectedPixels) {
    const frame=g.getImageData(0,0,W,H),data=frame.data;
    const color=tint?.match(/[a-f0-9]{2}/ig)?.map(v=>parseInt(v,16));
    for(let j=0;j<data.length;j+=4){
      if(!data[j+3])continue;
      const r=data[j],green=data[j+1],b=data[j+2];
      if(protectedPixels&&r>green+8&&r>b+14&&green>b-8&&r>56&&r<248&&green/r>.46){
        data[j+3]=0;continue;
      }
      if(color){
        const light=(.24*r+.64*green+.12*b)/150;
        for(let k=0;k<3;k++)data[j+k]=color[k]*Math.pow(light,.8)+Math.max(0,light-1.15)*64;
      }
    }
    g.putImageData(frame,0,0);
  }
  // Look for a broad horizontal change from top to trousers. A printed
  // detail, fastener or fold in one column is not enough to move the hem.
  function beltline(original,span,height,cx,p,estimate,longShot){
    const d=Math.max(2,Math.round(p.h*.037)),low=Math.round((longShot?2.06:1.46)*p.h);
    const high=Math.min(height-d-1,Math.round((longShot?3.72:2.55)*p.h));
    let best=42,end=estimate;
    for(let v=low;v<=high;v++){
      const changes=[];
      for(let j=-8;j<=8;j++){
        const x=Math.round(cx+p.w*j*.091);
        if(x<0||x>=span)continue;
        const a=((v-d)*span+x)*4,b=((v+d)*span+x)*4;
        changes.push(Math.hypot(original[a]-original[b],original[a+1]-original[b+1],original[a+2]-original[b+2]));
      }
      changes.sort((a,b)=>a-b);
      const score=changes[Math.floor(changes.length*.32)];
      if(score>best){best=score;end=v+d}
    }
    return end;
  }
  // The new wardrobe assets contain only the garment. Fit its whole front
  // to the local torso silhouette, keeping the collar below the face box.
  async function flatTop(g,pic,rect,people,i,slot,alpha){
    const p=people[i],cx=p.x+p.w/2,neck=p.y+p.h;
    const {left,right}=region(rect,people,i);
    const limit=Math.min(H,rect.y+rect.h),top=neck-.075*p.h;
    if(limit-neck<p.h*.45||cx-left<p.w*.45||right-cx<p.w*.45)
      throw Error('Choose a photo showing separate faces and more of the upper body.');
    const cloth=await image('/library/'+slot.wardrobe+'/image');
    const layer=surface();
    layer.drawImage(alpha,rect.x,rect.y,rect.w,rect.h);
    const start=Math.floor(left),span=Math.ceil(right)-start;
    // When the whole subject is visible, search down to the hips. The
    // shorter portrait estimate can otherwise end the shirt at the ribs.
    const longShot=slot.fullLength&&limit-neck>5*p.h;
    const y=Math.floor(neck),height=Math.min(Math.ceil(limit),Math.ceil(neck+(longShot?3.85:2.65)*p.h))-y;
    const silhouette=layer.getImageData(start,y,span,height);
    // Follow the center of the body, allowing a small lean relative to the head.
    // Stop at the first gap in the matte, even within the speaker’s half.
    const center=Math.round(cx)-start;
    const rows=[];
    for(const m of [.43,.57,.71,.85,.99]){
      const row=Math.round(m*p.h);
      if(row>=height)continue;
      const inside=x=>x>=0&&x<span&&silhouette.data[(row*span+x)*4+3]>110;
      if(!inside(center))continue;
      let l=center,r=center;
      while(inside(l-1))--l;
      while(inside(r+1))++r;
      if(r-l>p.w)rows.push({width:r-l,cx:start+(l+r)/2});
    }
    if(!rows.length)throw Error('I couldn’t locate the torso below this face. Check the face boxes or try a clearer photo.');
    rows.sort((a,b)=>a.width-b.width);
    const chest=rows[Math.floor(rows.length/2)];
    const clamp=(n,lo,hi)=>Math.min(Math.max(n,lo),hi);
    const x=cx+clamp(chest.cx-cx,-.25*p.w,.25*p.w);
    const w=clamp(chest.width*1.24,2.4*p.w,4.3*p.w);
    layer.globalCompositeOperation='copy';
    layer.drawImage(pic,rect.x,rect.y,rect.w,rect.h);
    const original=layer.getImageData(start,y,span,height).data;
    const expected=longShot?clamp((limit-neck)*.36,2.45*p.h,3.34*p.h):clamp(w*.84,1.75*p.h,2.12*p.h);
    const hem=beltline(original,span,height,x-start,p,expected,longShot);
    const h=y+hem-top;
    layer.clearRect(0,0,W,H);
    layer.globalCompositeOperation='source-over';
    layer.save();
    layer.beginPath();layer.rect(left,neck,right-left,limit-neck);layer.clip();
    // Keep the real collar, and allow enough room below it for both sleeves
    // when the visible body is particularly short relative to the head.
    const sh=cloth.naturalHeight,sw=cloth.naturalWidth;
    const sleeve=clamp(.97*p.h,h*.35,h*.46);
    layer.drawImage(cloth,0,0,sw,sh*.15,x-w/2,top,w,h*.15+1);
    layer.drawImage(cloth,0,sh*.15,sw,sh*.20,x-w/2,top+h*.15,w,sleeve-h*.15+1);
    layer.drawImage(cloth,0,sh*.35,sw,sh*.65,x-w/2,top+sleeve,w,h-sleeve);
    layer.restore();
    layer.globalCompositeOperation='destination-in';
    layer.drawImage(alpha,rect.x,rect.y,rect.w,rect.h);
    if(slot.tint)tintFabric(layer,slot.tint,false);
    // Retain soft lighting and folds without blending in a previous shirt’s
    // colors. Protect the throat, uncovered arms and every pixel above the chin.
    const frame=layer.getImageData(start,y,span,height);
    const data=frame.data;
    let visible=0;
    for(let v=0;v<height;v++){
      const dy=(y+v-neck)/p.h;
      let leftEdge=0,rightEdge=span-1;
      if(dy>.9){
        // Preserve forearms beyond a break in the person's silhouette.
        const inside=u=>silhouette.data[(v*span+u)*4+3]>75;
        leftEdge=rightEdge=Math.round(x)-start;
        while(leftEdge>0&&inside(leftEdge-1))leftEdge--;
        while(rightEdge<span-1&&inside(rightEdge+1))rightEdge++;
      }
      for(let u=0;u<span;u++){
        const k=(v*span+u)*4;
        if(!data[k+3])continue;
        const dx=Math.abs(start+u-cx)/p.w;
        const r=original[k],green=original[k+1],b=original[k+2];
        if(u<leftEdge||u>rightEdge||dy<.018||dy<.195-dx*dx*.89||(dy>.8&&dx>.84&&
            r>green+8&&r>b+14&&green>b-8&&green/r>.67&&green/r<.93)){
          data[k+3]=0;
          continue;
        }
        const light=.92+(.24*r+.64*green+.12*b)/1450;
        for(let c=0;c<3;c++)data[k+c]*=light;
        if(data[k+3]>100)visible++;
      }
    }
    if(visible<p.w*p.h*.12)throw Error('This photo doesn’t show enough of the selected person’s shirt.');
    layer.clearRect(0,0,W,H);
    layer.putImageData(frame,start,y);
    g.drawImage(layer.canvas,0,0);
  }
  async function clothing(g,photo,rect,people,i,slot,alpha){
    if(!slot.wardrobe&&!slot.tint&&!slot.preset)return;
    if(slot.wardrobe&&gallery.find(slot.wardrobe)?.garment==='flat')
      return flatTop(g,photo,rect,people,i,slot,alpha);
    const p=people[i],cx=p.x+p.w/2;
    const {left,right}=region(rect,people,i);
    const layer=surface(),neck=p.y+p.h;
    const ref=slot.wardrobe?(await gallery.request('/body/garment',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({photo:slot.wardrobe,confirm:true})
    })).boxes[0]:null;
    const full=ref && 1-ref.y-ref.h>3*ref.h;
    const bottom=full?rect.y+rect.h:Math.min(rect.y+rect.h,neck+p.h*2.52);
    if(bottom-neck<2)throw Error('Include more of the body below the face.');
    layer.save();layer.beginPath();
    layer.rect(left,neck-0.03*p.h,right-left,bottom-neck+0.03*p.h);layer.clip();
    // With a full-length reference use both silhouettes below the neckline.
    const x=p.w,y=p.h;
    if(full){
      layer.beginPath();layer.rect(left,neck+.12*y,right-left,bottom-neck);layer.clip();
    }else{
    layer.beginPath();layer.moveTo(cx-.38*x,neck+.1*y);
    layer.lineTo(cx-1.44*x,neck+.34*y);layer.lineTo(cx-1.78*x,bottom);
    layer.lineTo(cx+1.78*x,bottom);layer.lineTo(cx+1.44*x,neck+.34*y);
    layer.lineTo(cx+.38*x,neck+.1*y);layer.quadraticCurveTo(cx,neck+.63*y,cx-.38*x,neck+.1*y);layer.clip();
    }
    if(slot.wardrobe||slot.preset){
      const [cloth,mask]=slot.preset||await Promise.all([image('/library/'+slot.wardrobe+'/image'),image('/matte/outfit/'+slot.wardrobe)]);
      // Saved studio tops use a centered shoulder-up crop. Stretch the fabric
      // below the neckline only. Preserve buttons and lapels near the collar.
      const sx=cloth.naturalWidth,sy=cloth.naturalHeight;
      const source=surface(sx,sy);
      source.drawImage(cloth,0,0);source.globalCompositeOperation='destination-in';source.drawImage(mask,0,0,sx,sy);
      if(full){
        const scale=y/(sy*ref.h),w=sx*scale,h=sy*scale;
        layer.drawImage(source.canvas,cx-w*(ref.x+ref.w/2),neck-h*(ref.y+ref.h),w,h);
      }else{
      const width=x*4.7;
      const split=Math.min(bottom,neck+.58*y);
      layer.drawImage(source.canvas,0,.668*sy,sx,.276*sy,cx-width/2,neck,width,split-neck);
      if(bottom>split)layer.drawImage(source.canvas,0,.944*sy,sx,.056*sy,cx-width/2,split-1,width,bottom-split+1);
      }
    }else layer.drawImage(photo,rect.x,rect.y,rect.w,rect.h);
    layer.restore();layer.globalCompositeOperation='destination-in';
    layer.drawImage(alpha,rect.x,rect.y,rect.w,rect.h);
    const seam=layer.createLinearGradient(0,neck,0,bottom);
    seam.addColorStop(0,'transparent');seam.addColorStop(.06,'black');
    seam.addColorStop(.94,'black');seam.addColorStop(1,'transparent');
    layer.fillStyle=seam;layer.fillRect(0,0,W,H);
    tintFabric(layer,slot.tint,(!slot.wardrobe&&!slot.preset)||full);
    g.drawImage(layer.canvas,0,0);
  }
  async function motion(profile){
    if(profile==='avatar')return {sequence:starter||await window.studio.starterMotion(),source:[128,80,256,352]};
    const meta=await gallery.request('/profiles/'+profile);
    if(meta.status!=='ready')throw Error('Choose a prepared face.');
    const sequence=await readMotion(meta.idle);
    // Transform the source face center into the calibrated 512-pixel tile.
    const [x,y,rgt,btm]=meta.box,inv=new DOMMatrix(meta.matrix).inverse();
    const c=inv.transformPoint({x:(x+rgt)/2,y:(y+btm)/2});
    const w=Math.hypot(inv.a,inv.b)*(rgt-x),h=Math.hypot(inv.c,inv.d)*(btm-y);
    return {sequence,source:[c.x-w/2,c.y-h/2,w,h]};
  }
  let starter=null;
  function idle(p,t){
    const step=Math.floor(t/65)+p.offset,index=step%p.sequence.length;
    if(p.busy||index===p.index)return;
    p.busy=true;
    createImageBitmap(p.sequence[index],{resizeWidth:288,resizeHeight:288,resizeQuality:'medium'}).then(b=>{
      if(!current?.slots.includes(p)){b.close();return}
      p.last?.close();p.last=b;p.index=index;
    }).catch(()=>{}).finally(()=>p.busy=false);
  }
  function draw(g,p,bitmap){
    if(!bitmap)return;
    const {x,y,w,h}=p.rect;
    const [sx,sy,sw,sh]=p.source;
    const a=tileLayer;
    a.globalCompositeOperation='copy';a.drawImage(bitmap,0,0,512,512);
    // Feather around the fitted features, leaving the source hair and jawline
    // visible. No animation is inferred for a turned or obstructed body.
    a.globalCompositeOperation='destination-in';
    a.setTransform(sw*1.13/512,0,0,sh*1.08/512,sx-sw*.065,sy-sh*.04);
    a.drawImage(soft.canvas,0,0);a.resetTransform();
    g.drawImage(a.canvas,x-sx*w/sw,y-sy*h/sh,512*w/sw,512*h/sh);
  }
  function paint(mouth,speaking){
    const state=current;if(!state)return false;
    pen.drawImage(state.still,0,0);
    const t=performance.now();
    for(const [i,p] of state.slots.entries()){
      const talking=speaking&&voice===i;
      if(!talking)idle(p,t);
      draw(pen,p,talking?mouth:p.last);
    }
    return true;
  }
  async function open(photo,slots,animated){
    const version=++revision;
    // Reuse only this account's exact selected photo, including an in-flight
    // editor load. A later editor selection must not change the active frame.
    const path='/library/'+photo.id+'/image',editor=document.getElementById('fullImage');
    const url=editor&&new URL(studioPath(path),document.baseURI).href;
    const reuse=editor&&editor.src===url;
    const source=reuse?editor.decode().then(()=>editor):image(path);
    // Share compressed frames only within this open. Each listener still owns
    // its own bitmap, idle offset and playback clock.
    const requests=new Map();
    const motions=slots.map(({profile})=>{
      if(!profile)return null;
      if(!requests.has(profile))requests.set(profile,motion(profile));
      return requests.get(profile);
    });
    const [original,...sequences]=await Promise.all([source,...motions]);
    check(version);
    if(reuse&&(original.src!==url||original.currentSrc!==url))
      throw Error('The photo changed. Choose the scene again.');
    const rect=fit(original,slots),people=slots.map(p=>bounds(p,rect));
    if(people.length===2){
      const [a,b]=people;
      if(Math.min(a.x+a.w,b.x+b.w)>Math.max(a.x,b.x)&&Math.min(a.y+a.h,b.y+b.h)>Math.max(a.y,b.y))
        throw Error('The face boxes overlap. Move the boxes or try a different photo.');
    }
    const ready=[];
    let pic,alpha;
    try {
      pic=reuse?await createImageBitmap(original):original;
      check(version);
      const g=surface();
      g.fillStyle='#101614';g.fillRect(0,0,W,H);
      g.drawImage(pic,rect.x,rect.y,rect.w,rect.h);
      if(slots.some(s=>s.tint||s.wardrobe))alpha=await silhouette(photo.id);
      check(version);
      for(const [i,p] of slots.entries()){
        await clothing(g,pic,rect,people,i,p,alpha);
        check(version);
        const data=sequences[i];
        if(!data)continue;
        const offset=i*27%data.sequence.length;
        const last=await createImageBitmap(data.sequence[offset]);
        ready.push({...data,last,index:offset,offset,rect:people[i]});
      }
      check(version);
      close(current);
      current={still:g.canvas,slots:ready,animated,photo:photo.id,pic,rect,people,alpha};
      voice=null;paint(null,false);
    }catch(e){close({slots:ready,alpha,pic});throw e}
  }
  // Build one replacement in a separate buffer. Audio, current mouth frame
  // and both prepared idle sequences stay live while the outfit is loading.
  async function prepareOutfit(i,slot){
    const state=current,version=revision;
    if(!state?.animated||!state.people[i])throw Error('Choose an active speaker first.');
    const {pic,rect,people,still}=state;
    if((slot.wardrobe||slot.tint)&&!state.alpha){
      const mask=await silhouette(state.photo);
      if(version!==revision||state.alpha)mask.close();else state.alpha=mask;
      check(version);
    }
    const g=surface(),{left,right}=region(rect,people,i);
    g.drawImage(still,0,0);
    g.save();
    g.beginPath();g.rect(Math.round(left),0,Math.round(right)-Math.round(left),H);g.clip();
    g.drawImage(pic,rect.x,rect.y,rect.w,rect.h);
    await clothing(g,pic,rect,people,i,slot,state.alpha);
    g.restore();
    return ()=>{
      check(version);
      if(state!==current||still!==state.still)throw Error('The outfit changed before it was ready.');
      state.still=g.canvas;
    };
  }
  // A photo edit replaces the background under the existing face tiles.
  // The old frame remains playable until the caller has saved this revision.
  async function preparePhoto(sourceId,photo,slots,i){
    const state=current,version=revision;
    if(!state?.animated||state.photo!==sourceId||!state.people[i]||state.people.length!==slots.length)
      throw Error('The original scene is no longer active.');
    const {still,rect,people}=state;
    function verify(){
      check(version);
      if(state!==current||state.photo!==sourceId||state.still!==still)
        throw Error('The scene changed before the edited photo was ready.');
    }
    const pic=await image('/library/'+photo.id+'/image');
    verify();
    if(pic.naturalWidth!==(state.pic.naturalWidth??state.pic.width)||pic.naturalHeight!==(state.pic.naturalHeight??state.pic.height))
      throw Error('The edited photo must match the original framing.');
    const g=surface();
    g.fillStyle='#101614';g.fillRect(0,0,W,H);
    g.drawImage(pic,rect.x,rect.y,rect.w,rect.h);
    // Preserve the other person's overlay exactly. Rebuilding it with a new
    // silhouette could shift its boundary even where no pixels were edited.
    for(const [j,person] of slots.entries()){
      if(j===i||(!person.wardrobe&&!person.tint))continue;
      const {left,right}=region(rect,people,j);
      const start=Math.round(left),width=Math.round(right)-start;
      g.drawImage(still,start,0,width,H,start,0,width,H);
    }
    return ()=>{
      verify();
      // Invalidate old in-flight mask work, but keep the same speaker, live
      // mouth and both idle decoders. The next paint sees the new still.
      ++revision;
      state.alpha?.close();
      state.pic.close?.();
      Object.assign(state,{still:g.canvas,pic,photo:photo.id,alpha:null});
      return pic;
    };
  }
  // A prepared solo already has a registered, oriented photograph. Use its
  // existing face box for clothes, without detecting or refitting the person.
  async function soloLayer(person,rect,slot){
    const [l,t,r,b]=person.box;
    const boundsOfFace=bounds({x:l/person.width,y:t/person.height,
      w:(r-l)/person.width,h:(b-t)/person.height},rect);
    const layer=surface();
    await clothing(layer,person.base,rect,[boundsOfFace],0,{...slot,fullLength:person.full_body},person.mask);
    return layer.canvas;
  }
  return {paint,prepareOutfit,preparePhoto,soloLayer, starter:seq=>starter=seq, speaker:slot=>voice=slot,
    activate:(p,s)=>open(p,s,true),preview:(p,s)=>open(p,s,false),
    exit:async()=>{++revision;close(current);current=null;voice=null;if(loaded)window.studio.paint(tile)}};
})();
