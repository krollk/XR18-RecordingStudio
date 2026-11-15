"""Read-only reassessment. No credentials, model imports, or external API requests."""
import hashlib,json,re,subprocess
from pathlib import Path
from urllib.request import Request,urlopen

BASE=Path('/var/lib/xr18-studio/song-playability/20261112')
def read(p):return json.loads(p.read_text())
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def main():
    with urlopen(Request('http://127.0.0.1:8080/api/songs',json.dumps({'action':'read'}).encode(),
        {'Content-Type':'application/json','X-Studio-Client':'1'}),timeout=12) as response:
        library=json.load(response)
    song=next(s for s in library['songs'] if s['id']=='e5477aa8ab574aa2b117909dccf166e0')
    rows=[r for s in song['arrangement']['sections'] for r in s['lyrics']]
    report={r['line_number']:r for r in song['audio_quality']['lyrics']}
    unresolved=[r for r in rows if report[r['line_number']]['status']!='audio_estimate']
    added=[r for r in rows if r.get('timing_origin')]
    def words(text):return re.findall(r'[a-z]+',text.lower())
    collisions=[]
    for extra in added:
        part=words(extra['text'])
        for parent in rows:
            whole=words(parent['text'])
            if parent.get('timing_origin') or len(whole)<=len(part):continue
            if abs(parent['start_seconds']-extra['start_seconds'])>.25:continue
            if any(whole[i:i+len(part)]==part for i in range(len(whole)-len(part)+1)):
                collisions.append({'source_line':parent['line_number'],'added_fragment':extra['line_number'],
                    'onset_difference_seconds':round(extra['start_seconds']-parent['start_seconds'],3)})
    extended=[r['line_number'] for r in unresolved if '-' in r['text'] and len(r['text'].split())==1]
    one_word=[r['line_number'] for r in unresolved if len(r['text'].split())==1 and r['line_number'] not in extended]
    chords=[{'section':s['id'],'chords':s['chords']} for s in song['arrangement']['sections']]
    budget=read(BASE/'budget.json')
    clip=BASE/'sanctuary-forced-repair-v1/short/mix.mp3'
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'format=duration:stream=sample_rate,channels,start_time,duration','-of','json',str(clip)],text=True))
    result={'library_count':len(library['songs']),'saved_lyric_rows':len(rows),
        'published_rows':len(rows)-len(added),'unresolved_ids':[r['line_number'] for r in unresolved],
        'elongated_vocalisation_ids':extended,'single_word_repetition_ids':one_word,
        'potential_duplicate_fragments':collisions,'chord_event_count':sum(len(s['chords']) for s in song['arrangement']['sections']),
        'chords_sha256':digest(chords),'arrangement_sha256':digest(song['arrangement']),
        'remaining_guard_usd':budget['limit_usd']-budget['prior_guard_usd']-sum(r['cost_guard_usd'] for r in budget['results']),
        'paid_requests_this_audit':0,'audio_clip_probe':probe,'mutations':False}
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
