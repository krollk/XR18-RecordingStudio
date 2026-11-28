"""Source-first cloud lyric alignment with bounded retries and explicit scope."""
import asyncio,copy,hashlib,json,math,statistics,time
from pathlib import Path
import aiohttp
from .provider_credentials import runtime_token,check_key
from .lyric_words import match_word_timings
from .song_forced_quality import assess,read_limited,tokens

VERSION='cue-source-first-v2'
def fingerprint(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def finite(x):return type(x) in (int,float) and math.isfinite(x)

def analysis_variants(text,response=None):
    """Change only the alignment hypothesis, never the displayed source text."""
    words=tokens(text);variants=[]
    if '-' in text and words and all(w in ('hey','yeah','ah','oh','ooh','whoa') for w in words):
        variants.append('yeah' if 'yeah' in words else words[0])
    for width in range(1,min(7,len(words)//2+1)):
        if len(words)%width==0 and words==words[:width]*(len(words)//width):
            variants.append(' '.join(words[:-width]));break
    if response:
        lexical=[w for w in response.get('words',[]) if tokens(w.get('text',''))]
        kept=[w['text'] for w in lexical if finite(w.get('start')) and finite(w.get('end')) and w['end']-w['start']>=.005]
        if len(lexical)>=4 and finite(lexical[-1].get('start')) and finite(lexical[-1].get('end')) and lexical[-1]['end']-lexical[-1]['start']<.005:
            prefix=lexical[:-1]
            if all(finite(w.get('start')) and finite(w.get('end')) and w['end']-w['start']>=.005 for w in prefix):
                variants.append(' '.join(w['text'] for w in prefix))
        # Only omit collapsed interior slots; onset and final source word stay.
        if kept and lexical and kept[0]==lexical[0]['text'] and kept[-1]==lexical[-1]['text'] and len(kept)<len(lexical):
            variants.append(' '.join(kept))
    return list(dict.fromkeys(v for v in variants if tokens(v)!=words))[:2]

def pair_decision(row,first,second,first_bounds,second_bounds,variant=False):
    reasons=[];a=first;b=second
    for r,(start,end) in ((a,first_bounds),(b,second_bounds)):
        if not r['structural_checks_passed']:reasons+=r['rejection_reasons']
        if not finite(r.get('start_seconds')) or not finite(r.get('end_seconds')):reasons.append('Missing finite phrase boundary.');continue
        if r['start_seconds']-start<.15:reasons.append('Onset follows the crop boundary.')
        if end-r['start_seconds']<.1:reasons.append('Onset falls at the end of the crop.')
    onset_delta=abs(a['start_seconds']-b['start_seconds']) if finite(a.get('start_seconds')) and finite(b.get('start_seconds')) else None
    if onset_delta is None or onset_delta>.15:reasons.append('Onset changes by more than 0.15 seconds between audio windows.')
    end_delta=abs(a['end_seconds']-b['end_seconds']) if finite(a.get('end_seconds')) and finite(b.get('end_seconds')) else None
    end_ok=end_delta is not None and end_delta<=.3 and all(end-r['end_seconds']>=.08 for r,(_,end) in ((a,first_bounds),(b,second_bounds)))
    # A shortened hypothesis does not measure the ending of the full source line.
    if variant:end_ok=False
    accepted=not reasons
    decision = {'line_number':row['line_number'],'text':row['text'],'accepted':accepted,
        'start_seconds':statistics.mean([a['start_seconds'],b['start_seconds']]) if accepted else row.get('start_seconds'),
        'end_seconds':statistics.mean([a['end_seconds'],b['end_seconds']]) if accepted and end_ok else None,
        'scope':'line boundaries' if accepted and end_ok else 'line onset' if accepted else 'source estimate',
        'source_text_preserved':True,'analysis_variant_used':variant,'word_timings_verified':False,
        'onset_repeatability_seconds':onset_delta,'ending_repeatability_seconds':end_delta,
        'ending_measured':bool(accepted and end_ok),'reasons':list(dict.fromkeys(reasons)),
        'limitations':(['Analysis used a simplified source-text hypothesis; displayed text was not changed.'] if variant else [])+
            (['Ending is unmeasured; playback holds this cue until the next cue or section end.'] if accepted and not end_ok else [])}
    if accepted and end_ok:
        words = repeatable_words(row['text'], a, b)
        if words:
            decision['word_timings'] = words
    return decision


def repeatable_words(text, first, second):
    """Use the second window's observations when both give repeatable word boundaries."""
    a = match_word_timings(text, first.get('word_timings'))
    b = match_word_timings(text, second.get('word_timings'))
    if a and b and all(abs(x['start_seconds']-y['start_seconds']) <= .15 and
                       abs(x['end_seconds']-y['end_seconds']) <= .3 for x, y in zip(a, b)):
        return b
    return []

class AlignmentLimit(ValueError):
    pass


class CueClient:
    def __init__(self,runner,reference,manifest,transport,budget):
        self.runner=runner;self.reference=Path(reference);self.manifest=manifest;self.t=transport;self.budget=budget
        self.root=transport.ROOT/'cue-cache'/manifest['audio_sha256'];self.root.mkdir(parents=True,exist_ok=True)
        self.key=runtime_token('elevenlabs');self.calls=0;self.account=None;self.session=None
    async def __aenter__(self):
        self.session=aiohttp.ClientSession(headers={'xi-api-key':self.key},timeout=aiohttp.ClientTimeout(total=35,connect=8),trust_env=False)
        return self
    async def __aexit__(self,*args):await self.session.close()
    async def allowance(self):
        if self.account is not None:return
        self.account=(await check_key('elevenlabs',self.key))['allowance']
        s=self.account
        if s.get('tier')!='free' or s.get('allowed_to_extend_character_limit') or s.get('max_credit_limit_extension')!=0 or float((s.get('current_overage') or {}).get('amount',0))!=0:
            raise AlignmentLimit('Current trial permits included ElevenLabs credits only, with overages disabled.')
        if s['character_limit']-s['character_count']<1000:raise AlignmentLimit('Fewer than 1,000 included alignment credits remain; no request submitted.')
    async def align(self,rows,start,end,analysis_text=None):
        identity={'version':VERSION,'audio_sha256':self.manifest['audio_sha256'],'start':round(start,4),'end':round(end,4),
            'text':analysis_text or '\n'.join(r['text'] for r in rows),'line_numbers':[r['line_number'] for r in rows]}
        digest=fingerprint(identity);folder=self.root/digest;folder.mkdir(exist_ok=True)
        path=folder/'response.json';stage='cue:'+digest
        entry=next((r for r in self.budget['results'] if r['stage']==stage),None)
        if entry:
            if entry['status']!='succeeded' or not path.exists():raise ValueError('A previous alignment request is unresolved; duplicate submission blocked.')
            result=json.loads(path.read_text());cached=True
        else:
            if self.calls>=48 or self.runner.remaining()<6:raise AlignmentLimit('Alignment request or time limit reached. Remaining cues need review.')
            uncapped = self.budget.get('_uncapped', False)
            if not uncapped:
                await self.allowance()
                if self.t.committed(self.budget)+.05>self.budget['limit_usd']:raise AlignmentLimit('Shared budget blocks the alignment reserve; no request submitted.')
            audio=folder/'audio.wav'
            proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-ss',str(start),'-i',str(self.reference),
                '-t',str(end-start),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(audio),stderr=asyncio.subprocess.PIPE)
            try:_,err=await asyncio.wait_for(proc.communicate(),20)
            except BaseException:
                proc.kill();await proc.wait();raise
            if proc.returncode:raise ValueError('Pi audio conversion failed before upload.')
            self.t.save(folder/'input.json',identity)
            entry={'stage':stage,'model':'ElevenLabs Cue','status':'submitting','cost_guard_usd':.05,'reserved_usd':.05}
            self.budget['results'].append(entry);self.t.save(self.t.ROOT/'budget.json',self.budget)
            self.calls+=1;begin=time.monotonic();cached=False
            form=aiohttp.FormData();form.add_field('file',audio.read_bytes(),filename='album.wav',content_type='audio/wav');form.add_field('text',identity['text'])
            try:
                async with self.session.post('https://api.elevenlabs.io/v1/forced-alignment',data=form,allow_redirects=False) as response:
                    entry['http_status']=response.status
                    result=json.loads((await read_limited(response.content)).replace(self.key.encode(),b'[REDACTED]'))
                    self.t.save(path,result)
                    if response.status!=200:
                        error=AlignmentLimit if response.status in (401,403,429) else ValueError
                        raise error('ElevenLabs alignment returned HTTP '+str(response.status)+'. Response retained in the full log.')
                if uncapped:
                    entry.update(status='succeeded', cost_basis='Provider charges apply. Per-request credit count is unavailable.')
                else:
                    entry.update(status='succeeded',cost_guard_usd=0,usage_estimate_usd=0,cost_basis='Included free credits; overages disabled. Per-request credit count is unavailable.')
            except Exception as error:
                entry.update(status='failed_or_uncertain',failure=str(error));raise
            finally:
                entry['wall_seconds']=round(time.monotonic()-begin,3);self.t.save(self.t.ROOT/'budget.json',self.budget)
        self.runner.job['results'].append({**entry,'cached':cached,'cost_guard_usd':0 if cached else entry['cost_guard_usd'],
            'usage_priced_usd':0 if cached else entry.get('usage_estimate_usd')})
        check_rows=copy.deepcopy(rows)
        if analysis_text and len(rows)==1:check_rows[0]['text']=analysis_text
        quality=assess(check_rows,result,start,end-start,{})
        return quality,result

async def align_song(runner,reference,manifest,song,transport,budget):
    from .song_playability import lyric_rows
    rows=[copy.deepcopy(r) for r in lyric_rows(song) if r.get('text')]
    if not rows:raise ValueError('No sourced lyric text available for alignment.')
    for i,r in enumerate(rows):r['line_number']=r.get('line_number') or i+1
    duration=manifest['decoded_duration_seconds'];decisions={};evidence=[]
    async with CueClient(runner,reference,manifest,transport,budget) as cue:
        runner.save('Aligning the published lyrics with the album audio in ElevenLabs; keeping chord results separate.')
        full,raw=await cue.align(rows,0,duration);evidence.append({'kind':'full','quality':full,'response':raw})
        full_by={r['line_number']:r for r in full['lines']}
        provisional=[]
        for row in rows:
            t=row.get('start_seconds')
            if not finite(t):t=full_by[row['line_number']].get('start_seconds')
            if finite(t) and 0<=t<duration:row['start_seconds']=t;provisional.append(row)
        groups=[]
        for row in provisional:
            if not groups or row['start_seconds']-groups[-1][0]['start_seconds']>25:groups.append([])
            groups[-1].append(row)
        for group in groups:
            start=max(0,group[0]['start_seconds']-2);last=rows.index(group[-1])
            next_start=rows[last+1].get('start_seconds') if last+1<len(rows) else duration
            end=min(duration,next_start-.15 if finite(next_start) else group[-1]['start_seconds']+8)
            if end<=start:continue
            try:window,response=await cue.align(group,start,end)
            except AlignmentLimit as error:runner.save(str(error));break
            except (ValueError, TimeoutError, aiohttp.ClientError) as error:
                runner.save('Lyric window needs review: '+str(error));continue
            evidence.append({'kind':'window','start':start,'end':end,'quality':window,'response':response})
            for row,b in zip(group,window['lines']):
                a=full_by[row['line_number']]
                d=pair_decision(row,a,b,(0,duration),(start,end))
                if d['accepted']:decisions[row['line_number']]=d
        # Repair only disputed phrases. A request cap and the job deadline bound
        # work regardless of lyric count; no local model or full-song ASR retry.
        for index,row in enumerate(rows):
            if row['line_number'] in decisions:continue
            source=row.get('start_seconds')
            if not finite(source):continue
            following=next((r['start_seconds'] for r in rows[index+1:] if finite(r.get('start_seconds')) and r['start_seconds']>source+.3),duration)
            start=max(0,source-1.4);end=min(duration,following-.15,source+7)
            previous_end=rows[index-1].get('end_seconds') if index else None
            if finite(previous_end) and previous_end<source-.2:start=max(start,previous_end+.08)
            if end-start<.5:continue
            try:
                samples=[]
                for shift in (0,-.4):
                    q,res=await cue.align([row],max(0,start+shift),end);samples.append((q['lines'][0],res,(max(0,start+shift),end)))
                d=pair_decision(row,samples[0][0],samples[1][0],samples[0][2],samples[1][2])
                for variant in ([] if d['accepted'] else analysis_variants(row['text'],samples[0][1])):
                    altered=[]
                    for shift in (0,-.4):
                        q,res=await cue.align([row],max(0,start+shift),end,variant);altered.append((q['lines'][0],res,(max(0,start+shift),end)))
                    candidate=pair_decision(row,altered[0][0],altered[1][0],altered[0][2],altered[1][2],True)
                    evidence.append({'kind':'analysis_variant','line_number':row['line_number'],'analysis_text':variant,'responses':[s[1] for s in altered],'decision':candidate})
                    if candidate['accepted']:d=candidate;break
                evidence.append({'kind':'phrase','line_number':row['line_number'],'responses':[s[1] for s in samples],'decision':d})
                decisions[row['line_number']]=d
            except AlignmentLimit as error:runner.save(str(error));break
            except (ValueError, TimeoutError, aiohttp.ClientError) as error:
                runner.save('Lyric phrase needs review: '+str(error));continue
        result=[]
        for row in rows:
            d=decisions.get(row['line_number'],{'line_number':row['line_number'],'text':row['text'],'accepted':False,
                'start_seconds':row.get('start_seconds'),'end_seconds':row.get('end_seconds'),'reasons':['No stable cloud alignment completed within the job limits.']})
            result.append(d)
        accepted=sum(d['accepted'] for d in result)
        for d in result:
            if not d['accepted']:runner.save('Lyric '+str(d['line_number'])+' unresolved: '+' '.join(d['reasons']))
        runner.save(f'Lyric alignment: {accepted}/{len(result)} line starts accepted as estimates. Word-level accuracy is not independently verified.')
        output={'id':fingerprint([VERSION,manifest['audio_sha256'],result]),'provider':'ElevenLabs Cue','line_alignments':result,'words':[],
            'audio_sha256': manifest['audio_sha256'],
            'all_timings_verified':False,'version':VERSION}
        transport.save(runner.folder/'music-cue-alignment.json',{'output':output,'evidence':evidence,'free_allowance_before':cue.account,'new_requests':cue.calls})
        return output
