import importlib.util
from pathlib import Path

spec=importlib.util.spec_from_file_location('qwen_quality',Path(__file__).parents[1]/'scripts/qwen_lyric_quality.py')
q=importlib.util.module_from_spec(spec); spec.loader.exec_module(q)


def words(text):
    return [{'word':w,'start':2+i,'end':2.7+i} for i,w in enumerate(text.split())]


def test_text_changes_require_matching_independent_edits():
    info={'transcript':'and I was round here','word_line_ids':[1,1,1,1,1]}
    a=words('I was around here')
    b=words('I was around here')
    fixed=q.reconcile(info,a,b)
    assert fixed['transcript']=='I was around here'
    assert fixed['original_transcript']==info['transcript']
    c=words('and I was round here')
    assert q.reconcile(info,a,c)['transcript']==info['transcript']


def test_consensus_cannot_remove_an_entire_line():
    info={'transcript':'first missing line last','word_line_ids':[1,2,2,3]}
    heard=words('first last')
    assert q.reconcile(info,heard,heard)['transcript']==info['transcript']


def test_full_gate_requires_independent_and_shift_agreement():
    data=words('one two three four five six')
    # Starts at 12s so a 5s shifted crop preserves every cue.
    for row in data: row['start']+=10; row['end']+=10
    shifted=[{**r,'start':r['start']-5,'end':r['end']-5} for r in data]
    info={'transcript':'one two three four five six','word_line_ids':list(range(6)),
          'complete_line_ids':list(range(6)),'duration_seconds':40}
    assert not q.compare(info,data,data,data)['short_gate_passed']
    assert q.compare(info,data,data,data,shifted)['short_gate_passed']
    shifted[0]['start']+=.36
    assert not q.compare(info,data,data,data,shifted)['short_gate_passed']
    assert not q.compare(info,data,data[:-1],data,shifted)['first_pass']
