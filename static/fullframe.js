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
  function close(s){for(const p of s?.slots||[])p.last?.close()}
  function check(version){
    if(version!==revision)throw Error('The scene changed. Reopen the preview.');
  }
  function bounds(slot,rect) {
    return {x:rect.x+slot.x*rect.w,y:rect.y+slot.y*rect.h,w:slot.w*rect.w,h:slot.h*rect.h};
  }
  function fit(i){
    const scale=Math.min(W/i.naturalWidth,H/i.naturalHeight);
    const w=i.naturalWidth*scale,h=i.naturalHeight*scale;
    return {x:(W-w)/2,y:(H-h)/2,w,h};
  }
  function region(rect,people,i){
    const p=people[i],x=p.x+p.w/2;
    let left=rect.x,right=left+rect.w;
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
  async function clothing(g,photo,rect,people,i,slot,alpha){
    if(!slot.wardrobe&&!slot.tint)return;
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
    if(slot.wardrobe){
      const [cloth,mask]=await Promise.all([image('/library/'+slot.wardrobe+'/image'),image('/matte/outfit/'+slot.wardrobe)]);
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
    tintFabric(layer,slot.tint,!slot.wardrobe||full);
    g.drawImage(layer.canvas,0,0);
  }
  async function motion(profile){
    if(profile==='avatar')return {sequence:starter,source:[128,80,256,352]};
    const meta=await gallery.request('/profiles/'+profile);
    if(meta.status!=='ready')throw Error('Choose a prepared face.');
    const r=await fetch(studioPath(meta.idle),{cache:'no-store'});
    if(!r.ok)throw Error('The prepared face is unavailable.');
    const data=await r.arrayBuffer(),view=new DataView(data),sequence=[];
    for(let pos=0;pos<data.byteLength;){
      const n=view.getUint32(pos,true);pos+=4;
      if(!n||n>800000||n+pos>data.byteLength)throw Error('Invalid motion data.');
      sequence.push(new Blob([new Uint8Array(data,pos,n)],{type:'image/jpeg'}));pos+=n;
    }
    if(!sequence.length)throw Error('Motion data is missing.');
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
    const pic=await image('/library/'+photo.id+'/image');
    check(version);
    const rect=fit(pic),people=slots.map(p=>bounds(p,rect));
    if(people.some(p=>p.w<12||p.h<16))throw Error('Faces are too small. Use a closer photo.');
    if(people.length===2){
      const [a,b]=people;
      if(Math.min(a.x+a.w,b.x+b.w)>Math.max(a.x,b.x)&&Math.min(a.y+a.h,b.y+b.h)>Math.max(a.y,b.y))
        throw Error('The face boxes overlap. Move the boxes or try a different photo.');
    }
    const g=surface();
    g.fillStyle='#101614';g.fillRect(0,0,W,H);
    g.drawImage(pic,rect.x,rect.y,rect.w,rect.h);
    const alpha=slots.some(s=>s.tint||s.wardrobe)?await silhouette(photo.id):null;
    const ready=[];
    try {
      for(const [i,p] of slots.entries()){
        await clothing(g,pic,rect,people,i,p,alpha);
        check(version);
        if(!p.profile)continue;
        const data=await motion(p.profile);
        check(version);
        const offset=i*27%data.sequence.length;
        const last=await createImageBitmap(data.sequence[offset]);
        ready.push({...data,last,index:offset,offset,rect:people[i]});
      }
      check(version);
      close(current);
      current={still:g.canvas,slots:ready,animated};
      voice=null;paint(null,false);
    }catch(e){close({slots:ready});throw e}
    finally{alpha?.close()}
  }
  return {paint, starter:seq=>starter=seq, speaker:slot=>voice=slot,
    activate:(p,s)=>open(p,s,true),preview:(p,s)=>open(p,s,false),
    exit:async()=>{++revision;close(current);current=null;voice=null;if(loaded)window.studio.paint(tile)}};
})();
