"""Silent hardware group checks, using the durable room-sync restoration fixture.

Run prepare, exercise, sample, then finish. Native X AIR edits can be checked
between exercise and finish. No recorded performance or original mix is edited.
"""
import asyncio
import copy
import json
import sys
import time
from pathlib import Path
import check_room_sync as check

check.STATE = Path('/home/xradmin/group-level-check.json')
MEMBERS = [10, 13, 14]


def snapshot(state, label):
    room = check.sample(state, label)
    levels = [(i, room['actual_db'][i-1]) for i in MEMBERS]
    highest = max(levels, key=lambda pair: pair[1])
    state['samples'][-1].update(member_levels=levels, highest_input=highest[0],
                                highest_db=highest[1], all_off=highest[1] <= -90)
    check.persist(state)
    return room


def exercise(state):
    room = check.call('room', {'destination': 'main', 'refresh': True})
    assert not any(set(pair).intersection(MEMBERS) for pair in room['pairs'])
    groups = [g for g in copy.deepcopy(room['value']['groups']) if g['id'] != 'group-level-check']
    for group in groups:
        group['members'] = [i for i in group['members'] if i not in MEMBERS]
    groups = [group for group in groups if group['members']]
    groups.append({'id': 'group-level-check', 'name': 'Group level check',
                   'icon': 'drums', 'members': MEMBERS})
    room = check.call('room', check.request(room, action='groups', groups=groups))
    room = check.call('room', check.request(room, action='level', kind='group', target='group-level-check', db=0, commit=True))
    for i, db in zip(MEMBERS, [-8, -12, -18]):
        room = check.call('room', check.request(room, action='level', kind='input', target=i, db=db, commit=True))
    bases = copy.deepcopy(room['value']['bases'])
    for gain in (3, -60, -60, 3):
        room = check.call('room', check.request(room, action='level', kind='group', target='group-level-check', db=gain, commit=True))
        room = snapshot(state, 'Group gain ' + str(gain))
        assert room['value']['bases'] == bases
        assert room['value']['restore_gains']['group-level-check'] == 3
        expected = [-90]*3 if gain == -60 else [-5, -9, -15]
        assert all(abs(room['actual_db'][i-1]-db) < .1 for i, db in zip(MEMBERS, expected))
    for values, label in (({14: -2}, 'External controller changes highest'),
                          ({i: -90 for i in MEMBERS}, 'External controller all Off'),
                          ({13: -20}, 'External controller opens one input')):
        asyncio.run(check.write_console(state, {check.level_paths('main')[i-1]: check.wire(db, False) for i, db in values.items()}))
        room = snapshot(state, label)
        for i, db in values.items(): assert abs(room['actual_db'][i-1]-db) < .1
        assert not room['value']['gains'], 'Old group adjustment replayed'
    # A real concurrent console write during an unfinished browser gesture.
    room = check.call('room', check.request(room, action='level', kind='input', target=13, db=-18))
    asyncio.run(check.write_console(state, {check.level_paths('main')[9]: check.wire(-19, False)}))
    try:
        check.call('room', check.request(room, action='level', kind='input', target=13, db=-18, commit=True))
    except Exception as error:
        state['overlap_response'] = str(error)
    room = snapshot(state, 'Recovered after overlapping edits')
    assert abs(room['actual_db'][9] + 19) < .1
    room = check.call('room', check.request(room, action='level', kind='input', target=13, db=-17, commit=True))
    snapshot(state, 'App control remains available')
    check.persist(state)


if __name__ == '__main__':
    action = sys.argv[1]
    if action == 'prepare':
        check.prepare()
    else:
        state = json.loads(check.STATE.read_text())
        if action == 'exercise': exercise(state)
        elif action == 'sample': snapshot(state, sys.argv[2])
        elif action == 'finish': check.finish(state)
        else: raise ValueError('Unknown operation')
