"""Text reconciliation and timing checks; these are not calibrated accuracy."""
import difflib
import math
import re
import statistics


def normalize(word):
    return re.sub(r'[^a-z]', '', word.lower())


def qwen_words(output):
    # Schema verified from the hosted wrapper, whose actual key is timestamps.
    return [{'word':r['text'], 'start':r['start_time'], 'end':r['end_time']}
            for r in output['timestamps']]


def mapped(expected, words):
    result={}
    for block in difflib.SequenceMatcher(None,[normalize(w) for w in expected],
            [normalize(w['word']) for w in words],autojunk=False).get_matching_blocks():
        for i in range(block.size): result[block.a+i]=words[block.b+i]
    return result


def reconcile(info, first, second, recognizers='Qwen and WhisperX'):
    """Accept small word edits only when two independent recognizers agree.

    Preserve a full audit and the original text. Cross-line substitutions and
    substantial omissions are never silently accepted.
    """
    original=info['transcript'].split(); owners=info['word_line_ids']
    def edits(words):
        heard=[normalize(w['word']) for w in words]
        return {(a,b):heard[c:d] for tag,a,b,c,d in difflib.SequenceMatcher(None,
            [normalize(w) for w in original],heard,autojunk=False).get_opcodes() if tag!='equal'}
    a,b=edits(first),edits(second)
    accepted=[]
    for (start,end), replacement in a.items():
        if b.get((start,end)) != replacement or max(end-start,len(replacement))>4: continue
        affected=owners[start:end] or owners[max(0,start-1):max(0,start-1)+1]
        if not affected or len(set(affected))!=1: continue
        if end-start and owners.count(affected[0]) <= end-start: continue
        accepted.append({'start':start,'end':end,'before':original[start:end],
            'after':replacement,'line_id':affected[0],
            'basis':'Matching independent unprompted '+recognizers+' transcription edits'})
    text=original[:]; labels=owners[:]
    for edit in sorted(accepted,key=lambda x:x['start'],reverse=True):
        text[edit['start']:edit['end']]=edit['after']
        labels[edit['start']:edit['end']]=[edit['line_id']]*len(edit['after'])
    return {**info,'original_transcript':info['transcript'],'transcript':' '.join(text),
            'word_line_ids':labels,'text_corrections':accepted}


def valid(row, duration):
    a,b=row.get('start'),row.get('end')
    return all(type(v) in (int,float) and math.isfinite(v) for v in (a,b)) and 0<=a<b<=duration+.05


def compare(info, aligned, independent, unprompted, shifted=None, shift_seconds=5):
    expected=info['transcript'].split(); duration=info['duration_seconds']
    for words in (aligned,independent,unprompted,shifted or []):
        starts=[w['start'] for w in words if valid(w,duration)]
        if starts!=sorted(starts): raise ValueError('Nonchronological word timings')
    a,b,c=(mapped(expected,words) for words in (aligned,independent,unprompted))
    d=mapped(expected,shifted) if shifted is not None else {}
    rows=[]
    for identity in info['complete_line_ids']:
        indexes=[i for i,v in enumerate(info['word_line_ids']) if v==identity]
        if not indexes: raise ValueError('A target line was removed')
        i=indexes[0]
        x,y,z=a.get(i,{}),b.get(i,{}),c.get(i,{})
        coverage=all(j in a and valid(a[j],duration) for j in indexes)
        recognized=valid(y,duration) and valid(z,duration)
        delta=abs(x['start']-y['start']) if valid(x,duration) and valid(y,duration) else None
        shift=abs(x['start']-d[i]['start']-shift_seconds) if valid(x,duration) and i in d and valid(d[i],duration-shift_seconds) else None
        rows.append({'line_id':identity,'start_seconds':x.get('start'),
            'independent_start_seconds':y.get('start'),'unprompted_start_seconds':z.get('start'),
            'delta_seconds':delta,'shift_delta_seconds':shift,'coverage_complete':coverage,
            'recognized_independently':recognized,
            'agrees':coverage and recognized and delta is not None and delta<=.5,
            'shift_agrees':shift is not None and shift<=.35})
    deltas=[r['delta_seconds'] for r in rows if r['delta_seconds'] is not None]
    first_pass=len(rows)>=6 and all(r['agrees'] for r in rows)
    passed=first_pass and shifted is not None and all(r['shift_agrees'] for r in rows)
    return {'calibrated_accuracy':False,'all_timings_verified':False,'lines':rows,
        'checked':len(rows),'agree_within_500ms':sum(r['agrees'] for r in rows),
        'agree_shift_within_350ms':sum(r['shift_agrees'] for r in rows),
        'median_difference_seconds':statistics.median(deltas) if deltas else None,
        'maximum_difference_seconds':max(deltas) if deltas else None,
        'first_pass':first_pass,'short_gate_passed':passed,
        'text_corrections':info.get('text_corrections',[]),
        'limitations':['Independent model agreement is not ground-truth accuracy.',
            'Text corrections reflect agreement between recognizers; original source text is retained.',
            'This model supplies no calibrated singing-alignment confidence score.']}
