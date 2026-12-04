"""Read-only nefs 2.0 inventory/extractor, based on EgoEngineModding/ego.nefsedit.
Only writes extracted artifacts beneath this work directory. Never edits game files.
"""
import pathlib, struct, re, json, zlib, sys
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import paths  # noqa: E402
ROOT=paths.DR2    # the game folder (vendored copy: ROOT came from the file's own location)
OUT=paths.ROOT/"work"/"nefs_extract"    # CLI output (only used when run as a script)
u32=lambda b,o:struct.unpack_from('<I',b,o)[0]
def cstr(b,o):return b[o:b.index(b'\0',o)].decode('ascii')

class Archive:
 def __init__(self,b,base=0,secondary=None):
  self.b,self.base=b,base
  assert b[base:base+4]==b'NeFS' and u32(b,base+0x68)==0x20000
  self.p1,self.p6,self.p2,self.p7,self.p3,self.p4,self.p5,self.p8=struct.unpack_from('<8I',b,base+0x84)
  self.entries=list(struct.iter_unpack('<QIII',b[base+self.p1:base+self.p2]))
  self.infos=list(struct.iter_unpack('<IIIII',b[base+self.p2:base+self.p3]))
  self.volumes=[]
  for i in range(struct.unpack_from('<H',b,base+0x80)[0]):
   size,name,offset=struct.unpack_from('<QII',b,base+self.p5+16*i)
   self.volumes.append(cstr(b,base+self.p3+name))
  self.key=bytes.fromhex(b[base+0x24:base+0x64].decode())
  self.secondary=base if secondary is None else secondary
  self.items=[]
  for i,(start,shared,block,unknown) in enumerate(self.entries):
   parent,child,name,size,firstdup=self.infos[shared]
   path=self.path(i)
   self.items.append(dict(id=i,path=path,start=start,size=size,block=block,shared=shared))
 def path(self,i,seen=None):
  seen=set() if seen is None else seen
  if i in seen:return ''
  seen.add(i)
  info=self.infos[self.entries[i][1]]
  name=cstr(self.b,self.base+self.p3+info[2])
  return (self.path(info[0],seen)+'/'+name).strip('/') if info[0]!=i else name
 def locate_secondary(self):
  b=self.b;n=len(self.entries);m=len(self.infos)
  # Writable shared info entries have the known first-duplicate ID at +4.
  probe=b''.join(b'.{4}'+re.escape(struct.pack('<I',v[4])) for v in self.infos[:12])
  candidates=[]
  for match in re.finditer(probe,b,re.S):
   p7=match.start();p6=p7-n*4
   if p6<0:continue
   flags=list(struct.iter_unpack('<HH',b[p6:p7]))
   if not all(v<len(self.volumes) and f<32 for v,f in flags):continue
   if not all(u32(b,p7+j*8+4)==v[4] for j,v in enumerate(self.infos)):continue
   candidates.append(p6-self.p6)
  assert len(candidates)==1,(self.volumes,candidates)
  self.secondary=candidates[0]
 def inventory(self):
  for item in self.items:
   vol,flags=struct.unpack_from('<HH',self.b,self.secondary+self.p6+item['id']*4)
   item.update(volume=self.volumes[vol],flags=flags)
  return self.items
 def extract(self,item,data_dir=None):
  vol,flags=struct.unpack_from('<HH',self.b,self.secondary+self.p6+item['id']*4)
  with ((ROOT/'game' if data_dir is None else pathlib.Path(data_dir))/self.volumes[vol]).open('rb') as f:
   f.seek(item['start'])
   if item['block']==0xffffffff:return f.read(item['size'])
   result=bytearray();previous=0
   for i in range((item['size']+65535)//65536):
    end=u32(self.b,self.base+self.p4+4*(item['block']+i))
    block=f.read(end-previous);previous=end
    if flags&2:
     dec=Cipher(algorithms.AES(self.key),modes.ECB()).decryptor();block=dec.update(block)+dec.finalize()
    if flags&1:block=zlib.decompress(block,-15)
    result.extend(block[:min(65536,item['size']-len(result))])
   assert len(result)==item['size'],(item['path'],len(result),item['size'])
   return bytes(result)

def main():
 archives=[]
 with (ROOT/'game/game.nefs').open('rb') as f:
  first=f.read(128); f.seek(0); b=f.read(u32(first,0x64))
 archives.append(Archive(b))
 exe=(ROOT/'dirtrally2.exe').read_bytes()
 for m in re.finditer(b'NeFS',exe):
  base=m.start()
  if base+0x100<len(exe) and u32(exe,base+0x68)==0x20000:
   ar=Archive(exe,base); ar.locate_secondary();archives.append(ar)
 summary=[]
 for ar in archives:
  print(ar.volumes,'primary',hex(ar.base),'secondary',hex(ar.secondary),len(ar.entries))
  inventory=ar.inventory()
  (OUT/(ar.volumes[0]+'.inventory.json')).write_text(json.dumps(inventory,indent=2))
  summary.append(dict(volumes=ar.volumes,primary=ar.base,secondary=ar.secondary,items=len(inventory)))
  for item in inventory:
   if item['flags']&4:continue
   p=item['path'].lower()
   wanted=('hardware_settings' in p or p.endswith('language_eng.lng') or (('frontend/' in p or 'ui/' in p) and 'streamed_textures/' not in p and p.endswith(('.xml','.pkg','.swf','.gfx','.bin'))))
   if not wanted:continue
   target=OUT/'extracted'/item['path']; target.parent.mkdir(parents=True,exist_ok=True)
   target.write_bytes(ar.extract(item));print('Extracted',item['path'],item['size'])
 (OUT/'archives.json').write_text(json.dumps(summary,indent=2))
if __name__=='__main__':main()
