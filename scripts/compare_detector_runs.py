"""Compare matched public and dedicated detector receipts, including terminal failures."""
import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from statistics import median


def seconds(row, start, end):
    if not row.get(start) or not row.get(end):
        return None
    a,b = (datetime.fromisoformat(row[k].replace('Z','+00:00')) for k in (start,end))
    if a.tzinfo is None or b.tzinfo is None or b < a:
        raise ValueError('Invalid provider timestamp order or timezone')
    return (b-a).total_seconds()


def samples(entries):
    result = defaultdict(list)
    seen = set()
    for entry in entries:
        receipt = entry['receipt']
        if receipt.get('status') not in ('succeeded','failed','canceled','aborted') or not receipt.get('id'):
            raise ValueError('A terminal provider receipt is required')
        if receipt['id'] in seen:
            raise ValueError('Duplicate prediction receipt')
        seen.add(receipt['id'])
        sha = entry['audio_sha256']
        if not re.fullmatch('[a-f0-9]{64}',sha) or not receipt.get('version'):
            raise ValueError('Recording fingerprint and model version required')
        inputs = {k:v for k,v in receipt['input'].items() if k not in ('audio','music_input')}
        key = (sha,receipt['version'],json.dumps(inputs,sort_keys=True))
        result[key].append((receipt['status'],seconds(receipt,'created_at','started_at'),
                            seconds(receipt,'started_at','completed_at'),seconds(receipt,'created_at','completed_at')))
    return result


def compare(public, dedicated):
    a,b = samples(public),samples(dedicated)
    if not a or a.keys() != b.keys() or any(len(rows)!=len(b[key]) for key,rows in a.items()):
        raise ValueError('Supply equal attempts for matching audio, model version and detector inputs')
    if {e['receipt']['id'] for e in public} & {e['receipt']['id'] for e in dedicated}:
        raise ValueError('Public and dedicated samples contain the same prediction')
    def summary(groups):
        rows = [row for group in groups.values() for row in group]
        times={}
        for i,label in enumerate(('queue','execution','end_to_end'),1):
            values=[row[i] for row in rows if row[i] is not None]
            times[label]={'observed':len(values),'median_seconds':median(values) if values else None}
        return {'attempts':len(rows),'succeeded':sum(row[0]=='succeeded' for row in rows),'timing':times}
    return {'matched_recording_configurations':len(a),'public':summary(a),'dedicated':summary(b)}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('public',type=Path)
    parser.add_argument('dedicated',type=Path)
    args=parser.parse_args()
    print(json.dumps(compare(*(json.loads(p.read_text(encoding='utf8')) for p in (args.public,args.dedicated))),indent=2))
