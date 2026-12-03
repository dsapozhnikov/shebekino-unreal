// This script runs in the v34 source scope, exclusively in the offline bake.
window.exportV34Scene = async function (writeKey,mode,revision) {
  const write = async (name, body) => {
    const r = await fetch('/' + writeKey + '/' + name, {method: 'POST', body});
    if (!r.ok) throw Error('Could not write ' + name + ': ' + r.status);
  };
  const report = {source:'Swarogfrinan/shebekino-game',baseline:'v34 (cc9f8d1)',revision,roots:v34BakeRoots.length,
    skippedEffects:0,triangles:0,instances:0};
  const stamp = msg => console.log('[v34] '+msg);
  const withGround = (p) => ({...p,y:parkGround(p.x,p.z)});
  const stationDoors = Object.fromEntries(Object.entries(stationHallDoors).map(([id,door]) => {
    const street = id === 'street';
    const p = street ? eastStationGeometry.frontDoor : eastStationGeometry.rearDoor;
    return [id,{outer:withGround(stationThresholds[id]),inner:withGround(stationRoomThresholds[id]),
      enterAt:withGround({...stationHallPoint(door.x,Math.sign(door.z)*2.37),yaw:door.yaw+(street?.31:0)}),
      exitAt:withGround({...doorView(easternStation,p.x,street?eastStationGeometry.frontApproach.z+.43:p.z-.77),
        yaw:easternStation.angle+(street?Math.PI-.64:Math.PI/2+.24)})}];
  }));
  const navigation = {stops:stops.map((p,i)=>({...withGround(p),id:p.id||'v34-stop-'+i})),
    buildings:Object.fromEntries(Object.entries(buildings).map(([id,b])=>[id,{...b,outer:withGround(b.outer),inner:withGround(b.inner)}])),
    cafeDoors:{outer:withGround(cafeStreetPoint(.53)),inner:withGround({x:cafeSite.x+cafeSite.door,z:cafeSite.z+.23}),
      enterAt:withGround({x:cafeSite.x+cafeSite.door,z:cafeSite.z-1.55,yaw:0}),
      exitAt:withGround({...cafeStreetPoint(.90),yaw:cafeOuterDoor.angle+Math.PI})},
    stationDoors,grocer:{outer:withGround(doorView(groceryPlot,5.35,3.25)),inner:withGround(doorView(groceryPlot,5.35,-1.32)),
      angle:groceryPlot.angle},solids};
  await write('navigation.json',JSON.stringify(navigation));
  if(mode==='navigation')return {stops:navigation.stops.length,colliders:solids.length};

  const geometries=[],materials=[],textures=[],batches=[],chunks=[];
  const originals=[],materialIds=new Map(),geometryIds=new Map(),textureIds=new Map();
  let offset=0;
  function pack(arr,itemSize,type='f32'){
    const values=type==='f32'?(arr instanceof Float32Array?arr:new Float32Array(arr)):
      (arr instanceof Uint32Array?arr:new Uint32Array(arr));
    const desc={offset,count:values.length/itemSize,itemSize,type};
    chunks.push(values);offset+=values.byteLength;return desc;
  }
  function channel(a,size) {
    if (!a) return null;
    if (a.array instanceof Float32Array && !a.normalized && !a.isInterleavedBufferAttribute && a.itemSize===size) {
      return pack(a.array,size);
    }
    const data=new Float32Array(a.count*size);
    for(let i=0;i<a.count;i++){data[i*size]=a.getX(i);if(size>1)data[i*size+1]=a.getY(i);
      if(size>2)data[i*size+2]=a.getZ(i);if(size>3)data[i*size+3]=a.getW(i);}
    return pack(data,size);
  }
  function geomId(g,group){
    if(!geometryIds.has(g))geometryIds.set(g,new Map());
    const ids=geometryIds.get(g);
    const total=g.index?.count??g.attributes.position.count;
    const start=Math.max(group?.start??0,g.drawRange.start);
    const end=Math.min(total,(group?.start??0)+(group?.count??Infinity),g.drawRange.start+g.drawRange.count);
    const key=start+':'+end;
    if(start>=end)return null;
    if(ids.has(key))return ids.get(key);
    const id=geometries.length;ids.set(key,id);
    const pos=g.attributes.position;
    if(!g.attributes.normal)g.computeVertexNormals();
    const indices=new Uint32Array(end-start);
    for(let i=0;i<indices.length;i++)indices[i]=g.index?g.index.getX(start+i):start+i;
    geometries.push({name:g.type,position:channel(pos,3),normal:channel(g.attributes.normal,3),
      uv:channel(g.attributes.uv,2),color:channel(g.attributes.color,3),index:pack(indices,1,'u32')});
    return id;
  }
  function textureId(t) {
    if(!t?.image)return null;
    const image=t.image;
    let flips=textureIds.get(image);
    if(!flips){flips=new Map();textureIds.set(image,flips);}
    if(flips.has(t.flipY))return flips.get(t.flipY);
    const id=textures.length;
    flips.set(t.flipY,id);originals.push(image);
    textures.push({file:'textures/'+id+'.png',flipY:t.flipY,width:image.width,height:image.height});
    return id;
  }
  function matId(m){
    if(materialIds.has(m))return materialIds.get(m);
    const id=materials.length;materialIds.set(m,id);
    const map=m.map||m.uniforms?.fallback?.value;
    const water=m===waterMaterial;
    const color=m.color?.toArray()??(water?[.27,.45,.46]:[1,1,1]);
    materials.push({name:water?'Nezhegol water':m.name,color,texture:textureId(map),
      repeat:map?.repeat?.toArray()??[1,1],offset:map?.offset?.toArray()??[0,0],
      wrapS:map?.wrapS??T.ClampToEdgeWrapping,wrapT:map?.wrapT??T.ClampToEdgeWrapping,
      wrap:[map?.wrapS??T.ClampToEdgeWrapping,map?.wrapT??T.ClampToEdgeWrapping],
      rotation:map?.rotation??0,center:map?.center?.toArray()??[0,0],
      alphaTest:m.alphaTest||0,opacity:m.uniforms?.opacity?.value??m.opacity,transparent:m.transparent,side:m.side,
      roughness:m.roughness??(water?.22:.86),metalness:m.metalness??(water?.15:0),vertexColors:m.vertexColors,
      emissive:m.emissive?.toArray()??[0,0,0],emissiveIntensity:m.emissiveIntensity??0,water});
    return id;
  }
  const m=new T.Matrix4(),local=new T.Matrix4(),color=new T.Color(),fern=new T.Object3D();
  const batchGroups=new Map();
  function addMesh(mesh){
    const g=mesh.geometry;
    if(!g?.attributes.position)return;
    const proceduralFern=g.isInstancedBufferGeometry&&mesh.name==='Папоротники вдоль троп';
    if(g.isInstancedBufferGeometry&&!proceduralFern){report.skippedEffects++;return;}
    const groups=Array.isArray(mesh.material)?g.groups:[null];
    for(const group of groups){
      const mat=group?mesh.material[group.materialIndex]:mesh.material;
      if(!mat||!mat.visible||mat.opacity<.01){report.skippedEffects++;continue;}
      const geometry=geomId(g,group);
      if(geometry===null)continue;
      const material=matId(mat);
      if(proceduralFern)materials[material].color=[.12,.25,.07];
      const count=mesh.isInstancedMesh?mesh.count:(proceduralFern?g.attributes.origin.count:1);
      const key=geometry+':'+material+':'+Boolean(mesh.instanceColor);
      let groupData=batchGroups.get(key);
      if(!groupData){groupData={geometry,material,count:0,matrices:[],colors:mesh.instanceColor?[]:null};batchGroups.set(key,groupData);}
      const matrices = new Float32Array(count*16);
      const colors = mesh.instanceColor?new Float32Array(count*3):null;
      for(let i=0;i<count;i++){
        if(mesh.isInstancedMesh){mesh.getMatrixAt(i,local);m.multiplyMatrices(mesh.matrixWorld,local);}
        else if(proceduralFern){
          const a=g.attributes.origin,b=g.attributes.spec;fern.position.fromBufferAttribute(a,i);
          fern.rotation.y=b.getZ(i);fern.scale.set(b.getX(i),b.getY(i),b.getX(i));fern.updateMatrix();
          m.copy(fern.matrix);
        }else m.copy(mesh.matrixWorld);
        m.toArray(matrices,i*16);
        if(colors){mesh.getColorAt(i,color);color.toArray(colors,i*3);}
      }
      groupData.matrices.push(matrices);if(colors)groupData.colors.push(colors);
      groupData.count+=count;report.instances+=count;
      report.triangles+=geometries[geometry].index.count/3*count;
    }
  }
  scene.updateMatrixWorld(true);
  for(const root of v34BakeRoots){
    root.traverse(obj=>{if(obj.isMesh)addMesh(obj);});
  }
  stamp('Parsed geometry: '+geometries.length+' prototypes, '+materials.length+' materials, '+report.instances+' instances.');
  function combine(parts,size,count){
    const packed = new Float32Array(count*size);
    let i=0;for(const part of parts){packed.set(part,i);i+=part.length;}
    return pack(packed,size);
  }
  for(const {geometry,material,count,matrices,colors} of batchGroups.values()){
    batches.push({geometry,material,count,matrices:combine(matrices,16,count),
      colors:colors?combine(colors,3,count):null});
  }
  batchGroups.clear();
  stamp('Writing '+(offset/1048576).toFixed(1)+' MiB and '+textures.length+' textures.');
  await write('scene.bin',new Blob(chunks));chunks.length=0;
  async function saveImage(i){
    const src=originals[i];
    if(src instanceof HTMLImageElement && !src.complete)await src.decode();
    const w=src.naturalWidth||src.width,h=src.naturalHeight||src.height;
    if(!w||!h)throw Error('Missing image for texture '+i);
    const canvas=src instanceof HTMLCanvasElement?src:document.createElement('canvas');
    if(canvas!==src){
      canvas.width=w;canvas.height=h;
      const ctx=canvas.getContext('2d');
      if(ArrayBuffer.isView(src.data)){
        if(src.data.length!==w*h*4 || src.data.BYTES_PER_ELEMENT!==1)throw Error('Unsupported DataTexture '+i);
        const rgba=new Uint8ClampedArray(src.data.buffer,src.data.byteOffset,src.data.byteLength);
        ctx.putImageData(new ImageData(rgba,w,h),0,0);
      }else ctx.drawImage(src,0,0);
    }
    const blob = await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
    if(!blob)throw Error('Cannot encode texture '+i);
    await write('textures/'+i+'.png',blob);
    if(canvas!==src)canvas.width=canvas.height=1;
    textures[i].width=w;textures[i].height=h;
  }
  for(let i=0;i<textures.length;i+=4){
    await Promise.all(textures.slice(i,i+4).map((_,j)=>saveImage(i+j)));
    if(i%128===0)stamp('Textures '+i+'/'+textures.length);
  }
  Object.assign(report,{binaryBytes:offset,stops:navigation.stops.length,colliders:solids.length,
    prototypes:geometries.length,materials:materials.length,textures:textures.length,batches:batches.length});
  await write('scene.json',JSON.stringify({version:1,report,geometries,materials,textures,batches}));
  return report;
};
