import copy

import pytest

from studio import edits
from studio.storage import atomic_json, read_json


def legacy_document(tmp_path):
    doc = edits.Document(tmp_path/'songs.json', {})
    values = [{'songs': [{'title': title}]} for title in ('Original', 'Précédent')]
    atomic_json(doc.path, values[-1])
    atomic_json(doc.journal, {'revision': 'legacy', 'cursor': 1, 'base_hash': edits.digest(values[-1]),
                'entries': [{'id': f'entry-{i}', 'at': None, 'label': 'Previous edit', 'value': v}
                            for i, v in enumerate(values)]})
    return doc, values


def test_legacy_history_remains_undoable_after_saving(tmp_path):
    doc, values = legacy_document(tmp_path)
    original_entries = read_json(doc.journal)['entries']
    edit = {'songs': [{'title': 'Nouvelle 🎸'}]}
    expected = copy.deepcopy(edit)
    saved = doc.change('legacy', edit)
    edit['songs'][0]['title'] = 'Mutated input'
    saved['value']['songs'].clear()
    doc.state()['entries'][0]['value']['songs'].clear()
    assert doc.read()['value'] == expected
    assert read_json(doc.journal)['entries'][:-1] == original_entries
    assert read_json(doc.path) == expected

    def reopen():
        return edits.Document(doc.path, {})

    data = reopen().read()
    for prior in reversed(values):
        data = reopen().change(data['revision'], action='undo')
        assert data['value'] == prior
    for later in values[1:] + [expected]:
        data = reopen().change(data['revision'], action='redo')
        assert data['value'] == later
    assert not data['can_redo']


@pytest.mark.parametrize('interrupted_at', [1, 2, 3])
def test_interruption_keeps_the_committed_value_and_existing_history(tmp_path, monkeypatch, interrupted_at):
    doc, values = legacy_document(tmp_path)
    doc.read()  # Exercise cache recovery too.
    edit = {'songs': [{'title': 'New'}]}
    writes = 0

    def interrupt(path, value, **kwargs):
        nonlocal writes
        writes += 1
        if writes == interrupted_at:
            raise OSError('simulated interruption before durable write')
        atomic_json(path, value, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(edits, 'atomic_json', interrupt)
        with pytest.raises(OSError):
            doc.change('legacy', edit)

    restarted = edits.Document(doc.path, {})
    data = restarted.read()
    assert data == doc.read()
    expected = values if interrupted_at == 1 else values + [edit]
    assert data['value'] == expected[-1]
    for prior in reversed(expected[:-1]):
        data = restarted.change(data['revision'], action='undo')
        assert data['value'] == prior
