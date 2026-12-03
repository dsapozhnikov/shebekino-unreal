"""Merge the Dec 4 Lenina survey into the earlier public city. Requires NumPy, Pillow and Shapely 2.2."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image
import shapely

from cook import Source
from lenina_clip import cut_geometry
from lenina_route import envelope, load, splice_navigation, write

ATTRS = ("position", "normal", "uv", "color", "index")


def digest(blob):
    return hashlib.sha256(blob).digest()


class Inventory:
    def __init__(self, path):
        self.src = Source(path)
        self.texture_keys = []
        for t in self.src.data["textures"]:
            with Image.open(path/t["file"]) as image:
                rgb=image.convert("RGBA")
                self.texture_keys.append((rgb.size, bool(t["flipY"]), digest(rgb.tobytes())))
        self.material_keys = []
        for m in self.src.data["materials"]:
            value = {k:v for k,v in m.items() if k not in {"name", "texture", "detailGroup"}}
            texture = self.texture_keys[m["texture"]] if m.get("texture") is not None else None
            self.material_keys.append((json.dumps(value,sort_keys=True), texture))
        self.geometry_keys = []
        for g in self.src.data["geometries"]:
            h=hashlib.sha256()
            for name in ATTRS:
                a=self.src.read(g.get(name))
                h.update(name.encode())
                if a is not None:
                    h.update(str(a.shape).encode());h.update(a)
            self.geometry_keys.append(h.digest())
        self.world_records=[]
        self.multiset=Counter()
        for b in self.src.data["batches"]:
            matrices=self.src.read(b["matrices"])
            colors=self.src.read(b.get("colors"))
            keys=[(self.geometry_keys[b["geometry"]],self.material_keys[b["material"]],
                   digest(row.tobytes() + (colors[i].tobytes() if colors is not None else b"")))
                  for i,row in enumerate(matrices)]
            self.multiset.update(keys)
            self.world_records.append((b,matrices,colors,keys))


class Output:
    def __init__(self, path, inventories):
        self.path = path
        self.inputs = inventories
        base=inventories[0]
        self.tables={name:list(base.src.data[name]) for name in ("geometries","materials","textures")}
        self.lookups={name:{k:i for i,k in enumerate(keys)} for name,keys in (
            ("geometries",base.geometry_keys),("materials",base.material_keys),("textures",base.texture_keys))}
        (path/"textures").mkdir()
        for t in self.tables["textures"]:
            dest=path/t["file"]
            if not dest.exists():
                shutil.copyfile(base.src.root/t["file"],dest)
        shutil.copyfile(base.src.root/"scene.bin", path/"scene.bin")
        self.stream=(path/"scene.bin").open("ab")
        self.groups=defaultdict(list)
        self.stats=Counter()
        self.triangles=0

    def pack(self, array, typ):
        values=np.asarray(array,dtype="<u4" if typ=="u32" else "<f4",order="C")
        desc={"offset":self.stream.tell(),"count":len(values),"itemSize":values.shape[1],"type":typ}
        self.stream.write(values.tobytes())
        return desc

    def texture(self, idx):
        data=self.inputs[1]
        key=data.texture_keys[idx]
        lookup=self.lookups["textures"]
        if key not in lookup:
            i=len(self.tables["textures"]);lookup[key]=i
            t=data.src.data["textures"][idx]
            dst=f"textures/lenina-{i}.png"
            shutil.copyfile(data.src.root/t["file"],self.path/dst)
            self.tables["textures"].append({**t,"file":dst,"detailGroup":"lenina-iceberg"})
        return lookup[key]

    def material(self, idx, source):
        if not source:
            return idx
        data=self.inputs[source]
        lookup=self.lookups["materials"];key=data.material_keys[idx]
        if key not in lookup:
            m=dict(data.src.data["materials"][idx])
            if m.get("texture") is not None:
                m["texture"]=self.texture(m["texture"])
            lookup[key]=len(self.tables["materials"]);self.tables["materials"].append(m)
        return lookup[key]

    def geometry(self, idx, source):
        if not source:
            return idx
        data=self.inputs[source];key=data.geometry_keys[idx];lookup=self.lookups["geometries"]
        if key not in lookup:
            g=data.src.data["geometries"][idx].copy()
            for attr in ATTRS:
                a=data.src.read(g.get(attr))
                g[attr]=self.pack(a,"u32" if attr=="index" else "f32") if a is not None else None
            lookup[key]=len(self.tables["geometries"]);self.tables["geometries"].append(g)
        return lookup[key]

    def fragment(self, attrs, index):
        g={"name":"Lenina boundary"}
        for attr in ATTRS[:-1]:
            g[attr]=self.pack(attrs[attr],"f32") if attr in attrs else None
        g["index"]=self.pack(index,"u32")
        self.tables["geometries"].append(g)
        return len(self.tables["geometries"])-1

    def emit(self, geometry, material, matrices, colors):
        if not len(matrices):
            return
        k=(geometry,material,colors is not None)
        self.groups[k].append((matrices,colors))
        self.triangles+=len(matrices)*self.tables["geometries"][geometry]["index"]["count"]//3

    def finish(self):
        batches=[]
        for (g,m,tint), rows in self.groups.items():
            mats=np.concatenate([e[0] for e in rows])
            colors=np.concatenate([e[1] for e in rows]) if tint else None
            batches.append({"geometry":g,"material":m,"count":len(mats),"matrices":self.pack(mats,"f32"),
                            "colors":self.pack(colors,"f32") if colors is not None else None})
        self.stream.close()
        report={"source":"v34 city with locally clipped Lenina from 84e1a4e","triangles":self.triangles,
                "instances":sum(b["count"] for b in batches),"delta":dict(self.stats)}
        write(self.path/"scene.json",{"version":1,"report":report,**self.tables,"batches":batches})
        print(report,flush=True)


def merge_geometry(base, revised, destination, area):
    inputs=[Inventory(p) for p in (base,revised)]
    out=Output(destination,inputs)
    stats=out.stats
    for source,inv in enumerate(inputs):
        common=inputs[1-source].multiset.copy()
        for b,matrices,colors,keys in inv.world_records:
            same=[]; changed=[]
            for i,key in enumerate(keys):
                if common[key]:
                    common[key]-=1
                    same.append(i)
                else:
                    changed.append(i)
            if same and not source:
                out.emit(b["geometry"],b["material"],matrices[same],None if colors is None else colors[same])
                stats["identicalUncut"]+=len(same)
            if not changed:
                continue
            g=inv.src.data["geometries"][b["geometry"]]
            attributes={k:inv.src.read(g[k]) for k in ATTRS[:-1] if g.get(k)}
            index=inv.src.read(g["index"])
            p=attributes["position"]
            lo,hi=p.min(axis=0),p.max(axis=0)
            center=(lo+hi)*.5;size=(hi-lo)*.5
            ids=np.array(changed)
            tr=matrices[ids].reshape(-1,4,4).transpose(0,2,1)
            lin=tr[:,[0,2],:3];loc=tr[:,[0,2],3]
            centers=lin@center+loc;radius=np.abs(lin)@size
            lower=centers-radius;upper=centers+radius
            boxes=shapely.box(lower[:,0]-1e-8,lower[:,1]-1e-8,upper[:,0]+1e-8,upper[:,1]+1e-8)
            within,outside=shapely.covers(area,boxes),shapely.disjoint(area,boxes)
            keep=within if source else outside
            stats["newInterior" if source else "baseExterior"]+=int(np.sum(keep))
            chosen=ids[keep].tolist()
            for j in np.flatnonzero(~(within|outside)):
                i=ids[j]
                result=cut_geometry(attributes,index,tr[j],area,bool(source))
                if isinstance(result,str):
                    chosen.append(i)
                elif result is not None:
                    mesh=out.fragment(*result)
                    material=out.material(b["material"],source)
                    out.emit(mesh,material,matrices[i:i+1],None if colors is None else colors[i:i+1])
                    stats["newBoundary" if source else "baseBoundary"]+=1
            if chosen:
                out.emit(out.geometry(b["geometry"],source),out.material(b["material"],source),
                         matrices[chosen],None if colors is None else colors[chosen])
        print("Checked",("base","revised")[source],stats,flush=True)
    out.finish()


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("base","revised","world_js","destination"):
        cli.add_argument(key,type=Path)
    args=cli.parse_args()
    if args.destination.exists() and any(args.destination.iterdir()):
        raise ValueError("Choose an empty directory for the merged intermediate data")
    args.destination.mkdir(parents=True,exist_ok=True)
    route=load(args.revised/"lenina-route.json")
    if abs(route["length"]-634.616915)>1e-4 or route["source"]!="84e1a4ea7fb8cac1ed92d54803354c9fae962db3":
        raise ValueError("Unexpected Lenina revision or mileage")
    area=envelope(route,args.world_js)
    write(args.destination/"lenina-envelope.json",shapely.geometry.mapping(area))
    shutil.copyfile(args.revised/"lenina-route.json",args.destination/"lenina-route.json")
    splice_navigation(args.base,args.revised,args.destination,area,route)
    merge_geometry(args.base,args.revised,args.destination,area)


if __name__=="__main__":
    main()
