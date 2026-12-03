// Conservative tile coverage for the exported geometry, including large surfaces that
// cross many cells even when their object origins lie elsewhere.
module.exports = function tileList(scene, bytes, navigation) {
  const keys = new Map(), tile = 48;
  const f32 = d => new Float32Array(bytes.buffer,bytes.byteOffset+d.offset,d.count*d.itemSize);
  const bounds = scene.geometries.map(g => {
    const p=f32(g.position), min=[Infinity,Infinity,Infinity], max=[-Infinity,-Infinity,-Infinity];
    for(let i=0;i<p.length;i++) {const k=i%3;min[k]=Math.min(min[k],p[i]);max[k]=Math.max(max[k],p[i]);}
    return [min.map((v,k)=>(v+max[k])/2),min.map((v,k)=>(max[k]-v)/2)];
  });
  function add(x,z) {
    const key=x+','+z;
    if(keys.has(key))return;
    const isCentre=x>=-4&&x<=-1&&z>=-2&&z<=0;
    const rooms=x>=24&&x<=32&&z>=-1&&z<=0;
    const namedStop=navigation.stops.some(p=>p.x>=x*tile-12&&p.x<=(x+1)*tile+12&&
      p.z>=z*tile-12&&p.z<=(z+1)*tile+12);
    const step=rooms?0.5:isCentre||namedStop?1:2;
    keys.set(key,{x:x*tile,z:z*tile,step,resolution:tile/step+1});
  }
  for(const batch of scene.batches) {
    const [c,h]=bounds[batch.geometry], matrices=f32(batch.matrices);
    for(let i=0;i<matrices.length;i+=16){
      const interval = lane => {
        const a=matrices[i+lane],b=matrices[i+4+lane],d=matrices[i+8+lane];
        const center=a*c[0]+b*c[1]+d*c[2]+matrices[i+12+lane];
        const extent=Math.abs(a)*h[0]+Math.abs(b)*h[1]+Math.abs(d)*h[2];
        return [Math.floor((center-extent)/tile),Math.floor((center+extent)/tile)];
      };
      const [x0,x1]=interval(0),[z0,z1]=interval(2);
      for(let x=x0;x<=x1;x++)for(let z=z0;z<=z1;z++)add(x,z);
    }
  }
  for(const p of navigation.stops)add(Math.floor(p.x/tile),Math.floor(p.z/tile));
  // Sample the city centre early to surface typical generation cost.
  return [...keys.values()].sort((a,b)=>Math.hypot(a.x+116,a.z+9)-Math.hypot(b.x+116,b.z+9));
};
