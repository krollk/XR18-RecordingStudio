"""Validate supplied-text alignment without treating model agreement as truth."""
import math
from .lyric_words import discard_shared_observations, match_word_timings, tokens

async def read_limited(stream,limit=4*1024*1024):
    data=bytearray()
    async for chunk in stream.iter_chunked(65536):
        data.extend(chunk)
        if len(data)>limit:raise ValueError('Alignment response exceeds size limit.')
    return bytes(data)

def supplied_lines(song,start=0,end=float('inf')):
    return [r.copy() for s in song['arrangement']['sections'] for r in s.get('lyrics',[])
        if r.get('text') and not r.get('timing_origin') and start<=r['start_seconds']<end]

def transcript_for(rows):
    # Keep published display text intact; token normalization is only for matching.
    return '\n'.join(r['text'] for r in rows)

def assess(rows,response,offset,duration,previous):
    words=response.get('words',[]);wanted=[];owners=[];actual=[];indices=[]
    for row in rows:
        part=tokens(row['text']);wanted.extend(part);owners.extend([row['line_number']]*len(part))
    for i,word in enumerate(words):
        part=tokens(word.get('text',''));actual.extend(part);indices.extend([i]*len(part))
    sequence=actual==wanted and bool(wanted)
    finite=lambda n:type(n) in (int,float) and math.isfinite(n)
    valid=lambda w:all(finite(w.get(k)) for k in ('start','end')) and 0<=w['start']<w['end']<=duration+.03
    valid_words=[w for w in words if valid(w)]
    spans=[w['end']-w['start'] for w in valid_words]
    uniform=len(spans)>=8 and max(spans)-min(spans)<.0001
    reports=[]
    for row in rows:
        selected=[words[i] for i in dict.fromkeys(indices[p] for p,n in enumerate(owners) if n==row['line_number'])] if sequence else []
        reasons=[]
        if not sequence:reasons.append('Supplied text was not preserved exactly.')
        if not selected or not all(valid(w) for w in selected):reasons.append('Missing, zero-duration, non-finite or out-of-range word span.')
        if uniform:reasons.append('Uniform word durations resemble fabricated fallback timings.')
        if not reasons:
            # Cue may quantize an ordinary short word to 19–20 ms. Detect the
            # observed ~1 ms forced slots without rejecting that normal frame.
            if any(w['end']-w['start']<.005 for w in selected):reasons.append('A word is compressed below five milliseconds; review required.')
            if any(b['start']<a['start'] or b['start']<a['end']-.04 for a,b in zip(selected,selected[1:])):
                reasons.append('Word order or spans overlap inconsistently.')
            if any(w['end']-w['start']>5 for w in selected):reasons.append('A word absorbs more than five seconds; review required.')
        onset=offset+selected[0]['start'] if selected and finite(selected[0].get('start')) else None
        ending=offset+selected[-1]['end'] if selected and finite(selected[-1].get('end')) else None
        delta=onset-row['start_seconds'] if onset is not None and finite(row.get('start_seconds')) else None
        if delta is not None and abs(delta)>3:reasons.append('Onset is more than three seconds from the existing source cue.')
        prior=previous.get(row['line_number'],{});control=prior.get('status')=='audio_estimate'
        reports.append({'line_number':row['line_number'],'start_seconds':onset,'end_seconds':ending,
            'structural_checks_passed':not reasons,'rejection_reasons':reasons,
            'previously_unresolved':not control,'control':control,'existing_cue_delta_seconds':delta,
            'word_count':len(selected),'word_losses':[w.get('loss') for w in selected]})
        if not reasons:
            words_for_line = match_word_timings(row['text'], selected, offset, duration)
            if words_for_line:
                reports[-1]['word_timings'] = words_for_line
    discard_shared_observations(reports)
    controls=[r for r in reports if r['control']]
    passed=len(controls)>=3 and all(r['structural_checks_passed'] and r['existing_cue_delta_seconds'] is not None and abs(r['existing_cue_delta_seconds'])<=.5 for r in controls)
    passed=passed and any(r['structural_checks_passed'] and r['previously_unresolved'] for r in reports)
    return {'short_gate_passed':passed,'lines':reports,'supplied_text_preserved':sequence,
        'uniform_timing_rejected':uniform,'word_count':len(words),'invalid_word_count':len(words)-len(valid_words),
        'provider_loss':response.get('loss'),'independently_calibrated_accuracy':False,
        'note':'Control timings are existing AI estimates. Agreement and provider loss are not an accuracy measurement. No universal loss threshold is assumed.'}
