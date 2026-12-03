// Original walkable() and parkGround() are evaluated in the original v34 coordinate
// system, while furniture and walls stay separate exact collision footprints.
window.exportV34Grid=async function(key,tiles) {
  const chunks=[],metadata=[],missing=-32768;
  const road=typeof belgorodRoad==='undefined'?null:belgorodRoad;
  const bridgeDeck=railDeckY();
  const start=performance.now();
  let offset=0,samples=0,accepted=0;
  function sample(x,z) {
    // Outside the old city the added game road is the only accessible surface.
    if(road && x<road.startX-48){
      const y=road.groundAt(x,z);
      return y===null?missing:Math.round(y*100);
    }
    // On the bridge axis choose the upper deck attainable via its original ramps.
    hero.position.set(x,bridgeDeck,z);
    if(!terrainWalkable(x,z))return missing;
    const y=parkGround(x,z);
    if(!Number.isFinite(y)||y*100<=missing||y*100>32767)throw Error('Invalid v34 terrain height '+x+' '+z+' '+y);
    return Math.round(y*100);
  }
  for(const [index,t] of tiles.entries()){
    const {x,z,step,resolution:n}=t,values=new Int16Array(n*n);
    let valid=0;
    for(let j=0;j<n;j++)for(let i=0;i<n;i++){
      const h=sample(x+i*step,z+j*step);values[j*n+i]=h;if(h!==missing)valid++;
    }
    if(valid){
      metadata.push({...t,offset});chunks.push(values);offset+=values.byteLength;accepted+=valid;
    }
    samples+=n*n;
    if(index%40===0)console.log('[v34] Ground '+index+'/'+tiles.length+' after '+((performance.now()-start)/1000).toFixed(1)+'s');
  }
  const report={tiles:metadata.length,candidates:tiles.length,samples,walkable:accepted,bytes:offset};
  for(const [name,body] of [['navigation-grid.bin',new Blob(chunks)],['navigation-grid.json',JSON.stringify({
    file:'navigation-grid.bin',version:1,tileSize:48,noData:missing,unit:'cm',type:'int16-le',axisOrder:'zx',
    excludesSolidFootprints:true,tiles:metadata,report})]]){
    const r=await fetch('/'+key+'/'+name,{method:'POST',body});if(!r.ok)throw Error(name);
  }
  return report;
};
