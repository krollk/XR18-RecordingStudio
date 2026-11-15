import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from studio.edits import Document, EditConflict
from studio.storage import atomic_json, StudioError
from studio.timing_repair import TimingRepair
from studio.timing_review import items, overlay

class ReviewTests(unittest.TestCase):
    def test_whisky_review_apply_and_undo(self):
        asyncio.run(self.exercise())

    async def exercise(self):
        evidence=json.loads(Path('artifacts/xrsm-5/v2/v21-app-validation.json').read_text())['research']['latest']
        original=copy.deepcopy(evidence)
        with tempfile.TemporaryDirectory(dir='artifacts/xrsm-5') as directory:
            root=Path(directory)
            document=Document(root/'songs.json',{'version':1,'songs':[copy.deepcopy(evidence['song'])]})
            studio=SimpleNamespace(lock=asyncio.Lock(),_require_idle=lambda:None,config=SimpleNamespace(routing_backup=root/'state'/'routing.json'),storage=SimpleNamespace(check=lambda:None))
            repair=TimingRepair(SimpleNamespace(studio=studio,document=document,read=document.read))
            repair.context=lambda song:evidence['mapping']
            evidence['revision']=document.read()['revision']
            repair.path(evidence['id']).mkdir(parents=True)
            atomic_json(repair.path(evidence['id'])/'job.json',evidence)
            before=document.read()
            keys=items(evidence)
            lyric=next(k for k,v in keys.items() if v[0]['name']=='Verse 3' and v[1]=='lyric' and v[2]['index']==3)
            chord=next(k for k,v in keys.items() if v[0]['name']=='Chorus 2' and v[1]=='chord')
            deferred=next(k for k,v in keys.items() if v[0]['name']=='Chorus 2' and v[1]=='lyric' and v[3])
            uncertain=next(k for k,v in keys.items() if not v[3])
            async def command(action,**extra):
                return await repair.command({'action':'timing-repair-'+action,'id':evidence['id'],'revision':document.read()['revision'],**extra})
            for key,choice in [(lyric,'accept'),(chord,'accept'),(deferred,'defer'),(uncertain,'defer')]:
                await command('review',item=key,choice=choice)
            self.assertEqual(before,document.read())
            with self.assertRaises(StudioError):await command('review',item=uncertain,choice='accept')
            self.assertEqual(repair.read(evidence['id'])['sections'],original['sections'])
            await command('apply-selected')
            after=document.read(); saved=after['value']['songs'][0]
            for old,new in zip(original['song']['arrangement']['sections'],saved['arrangement']['sections']):
                self.assertEqual({k:v for k,v in old.items() if k not in ('lyrics','chords')},{k:v for k,v in new.items() if k not in ('lyrics','chords')})
                if old['name']!='Chorus 2':self.assertEqual(old['chords'],new['chords'])
                for index,(a,b) in enumerate(zip(old['lyrics'],new['lyrics'])):
                    if old['name']=='Verse 3' and index==3:self.assertEqual(a['text'],b['text'])
                    else:self.assertEqual(a,b)
            updated=repair.read(evidence['id'])
            self.assertEqual(set(updated['applied']),{lyric,chord})
            self.assertEqual(updated['choices'][deferred],'defer')
            self.assertEqual(updated['sections'],original['sections'])
            with self.assertRaises(StudioError):await command('apply-selected')
            await command('review',item=deferred,choice='accept')
            await command('apply-selected')
            self.assertEqual(len(repair.read(evidence['id'])['applied']),3)
            document.change(document.read()['revision'],action='undo')
            self.assertEqual(document.read()['value'],after['value'])
            document.change(document.read()['revision'],action='undo')
            self.assertEqual(document.read()['value'],before['value'])
            with self.assertRaises(EditConflict):await command('review',item=deferred,choice='defer')

    def test_chord_overlay_retains_both_sides_and_unknown(self):
        unknown={'chord':'G','bar':None,'beat':None}
        section={'bars':4,'chords':[{'chord':'F','bar':1,'beat':1,'duration_beats':16},unknown]}
        overlay(section,{'chord':'C','bar':2,'beat':1,'repair_position':{'start':1,'end':2}},4)
        self.assertEqual([(c['chord'],c.get('repair_position')) for c in section['chords'][:3]],[('F',{'start':0,'end':1}),('C',{'start':1,'end':2}),('F',{'start':2,'end':4})])
        self.assertEqual(section['chords'][3],unknown)

if __name__=='__main__':unittest.main()
