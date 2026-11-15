"""Package existing pinned public weights for automatic upload; no inference."""
import hashlib
import io
import json
from pathlib import Path
import tarfile

CACHE=Path('/var/lib/xr18-studio/audio-models/hub')
OUT=Path('/var/lib/xr18-studio/cloud-model-transfer-32m')
PINS={'models--adefossez--HTDemucs':'cbc8a9b1a87023b7fd74e7b3412e6321c0eab003',
      'models--Systran--faster-whisper-medium.en':'a29b04bd15381511a9af671baec01072039215e3',
      'models--Systran--faster-whisper-small.en':'d1d751a5f8271d482d14ca55d9e2deeebbae577f'}
LIMIT=32*1024*1024

class Parts:
    def __init__(self): self.parts=[]; self.file=None; self.size=0; self.hash=None
    def finish_part(self):
        if self.file:
            self.file.close()
            self.parts.append({'name':self.path.name,'bytes':self.size,'sha256':self.hash.hexdigest()})
            self.file=None
    def write(self,data):
        view=memoryview(data)
        while view:
            if self.file is None:
                self.path=OUT/f'model-cache.tar.part{len(self.parts):03d}'
                self.file=self.path.open('wb'); self.size=0; self.hash=hashlib.sha256()
            block=view[:LIMIT-self.size]; self.file.write(block); self.hash.update(block)
            self.size+=len(block); view=view[len(block):]
            if self.size==LIMIT: self.finish_part()
        return len(data)

def main():
    OUT.mkdir(mode=0o755,exist_ok=True)
    if (OUT/'manifest.json').exists():
        print('Existing model transfer manifest; no repackaging.'); return
    entries=[]
    for repo,revision in PINS.items():
        assert (CACHE/repo/'refs/main').read_text().strip()==revision
        for file in sorted((CACHE/repo/'snapshots'/revision).rglob('*')):
            if file.is_file():
                actual=file.resolve(strict=True)
                assert actual.is_relative_to(CACHE.resolve())
                entries.append((file.relative_to(CACHE).as_posix(),actual))
    stream=Parts(); files=[]
    with tarfile.open(fileobj=stream,mode='w|') as archive:
        for name,path in entries:
            digest=hashlib.sha256()
            with path.open('rb') as source:
                for chunk in iter(lambda:source.read(1024*1024),b''): digest.update(chunk)
            archive.add(path,arcname=name,recursive=False)
            files.append({'path':name,'bytes':path.stat().st_size,'sha256':digest.hexdigest()})
        for repo,revision in PINS.items():
            data=revision.encode(); info=tarfile.TarInfo(repo+'/refs/main'); info.size=len(data)
            archive.addfile(info,io.BytesIO(data))
    stream.finish_part()
    manifest={'format':'tar-split-v1','pins':PINS,'parts':stream.parts,'files':files}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2))
    print(json.dumps({'parts':len(stream.parts),'bytes':sum(p['bytes'] for p in stream.parts),'models':len(PINS)}))

if __name__=='__main__': main()
