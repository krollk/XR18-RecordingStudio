"""XRSM-114: a successful edit must reopen with the same payload and revision."""
from copy import deepcopy
from dataclasses import replace

import pytest

from studio import edits
from studio.service import Studio
from studio.showtime import Showtime
from studio.storage import StudioError, read_json
from test_songs import song


async def save(studio, revision, title):
    return await studio.command("songs", {
        "action": "save", "revision": revision, "songs": [{**song(), "title": title}],
    })


@pytest.mark.parametrize("first", ["mirror-failed", "mirror-replaced", "final-journal-failed"])
async def test_multiple_failed_mirrors_keep_latest_revision_and_undo(config, fake_engine, monkeypatch, first):
    studio = Studio(config, fake_engine)
    doc = studio.songs.document
    original = await save(studio, studio.songs.read()["revision"], "Original")
    write = edits.atomic_json
    mirrored = False

    def interrupt(path, value, **kwargs):
        nonlocal mirrored
        if path == doc.path:
            if not mirrored and first != "mirror-failed":
                write(path, value, **kwargs)
                mirrored = True
                if first == "final-journal-failed":
                    return
            raise OSError("Compatibility copy unavailable")
        if path == doc.journal and first == "final-journal-failed" and mirrored:
            # Fail only the follow-up write that clears the interrupted mirror allowance.
            if value["entries"][value["cursor"]]["value"]["songs"][0]["title"] == "First":
                raise OSError("Final journal flush failed")
        write(path, value, **kwargs)

    current = original
    with monkeypatch.context() as patch:
        patch.setattr(edits, "atomic_json", interrupt)
        for title in ("First", "Second", "Third"):
            previous = current
            current = await save(studio, previous["revision"], title)
            assert current["revision"] != previous["revision"]
            assert current["songs"] == [{**song(), "title": title}]
            fresh = Studio(config, fake_engine)
            result = await fresh.command("songs", {
                "action": "save-recover", "original": previous["songs"][0], "song": {**song(), "title": title},
            })
            assert result["saved"] and result["library"]["songs"] == current["songs"]
            assert result["library"]["revision"] == current["revision"]
        assert read_json(doc.path)["songs"][0]["title"] == ("First" if mirrored else "Original")
    undo = await studio.command("songs", {"action": "undo", "revision": current["revision"]})
    assert undo["songs"] == [{**song(), "title": "Second"}]
    redo = await studio.command("songs", {"action": "redo", "revision": undo["revision"]})
    assert redo["songs"] == current["songs"]
    assert read_json(doc.path)["songs"] == redo["songs"]


@pytest.mark.parametrize("replaced", ["revision", "payload", "journal-payload"])
async def test_concurrent_replacement_never_acknowledges_a_stale_save(config, fake_engine, monkeypatch, replaced):
    studio = Studio(config, fake_engine)
    doc = studio.songs.document
    original = await save(studio, studio.songs.read()["revision"], "Original")
    write = edits.atomic_json
    other = {**song(), "title": "External change"}
    mirror_written = False

    def concurrent_edit(path, value, **kwargs):
        nonlocal mirror_written
        write(path, value, **kwargs)
        if path == doc.path:
            mirror_written = True
            if replaced == "payload":
                write(path, {"version": 1, "songs": [other]})
        elif path == doc.journal and mirror_written and replaced == "revision":
            write(path, {**value, "revision": "other-writer"}, **kwargs)
        elif path == doc.journal and mirror_written and replaced == "journal-payload":
            changed = deepcopy(value)
            changed["entries"][changed["cursor"]]["value"]["songs"] = [other]
            write(path, changed, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(edits, "atomic_json", concurrent_edit)
        with pytest.raises(StudioError) as problem:
            await save(studio, original["revision"], "My edit")
        assert problem.value.status in (409, 503)
    reopened = Studio(config, fake_engine).songs.read()
    assert studio.songs.read() == reopened
    if replaced != "revision":
        assert reopened["songs"] == [other]
    else:
        assert reopened["revision"] == "other-writer"


async def test_version_only_write_must_reopen_the_new_history_head(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    doc = studio.songs.document
    original = await save(studio, studio.songs.read()["revision"], "Original")
    write = edits.atomic_json
    previous = read_json(doc.journal)

    def revert_version(path, value, **kwargs):
        write(path, value, **kwargs)
        if path == doc.journal:
            write(path, previous, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(edits, "atomic_json", revert_version)
        with pytest.raises(StudioError) as error:
            await studio.command("songs", {
                "action": "version-major", "song_id": original["songs"][0]["id"], "revision": original["revision"],
            })
        assert error.value.status == 503
    assert await studio.command("songs", {"action": "read"}) == original
    assert doc.version_index() == previous["song_versions"]


@pytest.mark.parametrize("after_replace", [False, True], ids=["before-replace", "after-replace"])
async def test_journal_fault_after_failed_mirror_recovers_actual_commit(
    config, fake_engine, monkeypatch, after_replace
):
    studio = Studio(config, fake_engine)
    doc = studio.songs.document
    original = await save(studio, studio.songs.read()["revision"], "Original")
    write = edits.atomic_json

    def fault(path, value, **kwargs):
        if path == doc.path:
            raise OSError("Mirror unavailable")
        if path == doc.journal and value["entries"][value["cursor"]]["value"]["songs"][0]["title"] == "Second":
            if after_replace:
                write(path, value, **kwargs)
            raise OSError("Journal interrupted")
        write(path, value, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(edits, "atomic_json", fault)
        first = await save(studio, original["revision"], "First")
        with pytest.raises(StudioError) as error:
            await save(studio, first["revision"], "Second")
        assert error.value.status == 503
    fresh = Studio(config, fake_engine)
    recovered = await fresh.command("songs", {
        "action": "save-recover", "original": first["songs"][0], "song": {**song(), "title": "Second"},
    })
    assert recovered["saved"] is after_replace
    assert recovered["library"]["songs"][0]["title"] == ("Second" if after_replace else "First")


@pytest.mark.parametrize("action", [
    "full", "catalog", "read-song", "save", "save-recover", "version-list", "showtime",
])
async def test_missing_drive_is_not_an_empty_library(config, fake_engine, tmp_path, action):
    studio = Studio(config, fake_engine)
    original = await save(studio, studio.songs.read()["revision"], "Present")
    assert studio.songs.catalog()["songs"][0]["title"] == "Present"
    payload = {"action": action, "song_id": "song-one", "revision": original["revision"],
               "songs": [song()], "song": deepcopy(original["songs"][0])}
    if action in ("full", "catalog"):
        payload = {"action": "read", "view": action}
    detached = config.drive.rename(tmp_path / "detached")
    try:
        with pytest.raises(StudioError) as error:
            if action == "showtime":
                Showtime(studio).catalogue()
            else:
                await studio.command("songs", payload)
        assert error.value.status == 503 and "drive" in str(error.value).lower()
        assert not config.drive.exists()
    finally:
        detached.rename(config.drive)
    reopened = studio.songs.read()
    assert reopened["songs"] == original["songs"] and reopened["revision"] == original["revision"]


def test_drive_detached_during_library_read_cannot_return_empty(config, fake_engine, tmp_path, monkeypatch):
    studio = Studio(config, fake_engine)
    original = studio.songs.save({"revision": studio.songs.read()["revision"], "songs": [song()]})
    fresh = Studio(config, fake_engine)
    read = fresh.songs.document.read
    detached = tmp_path / "detached"

    def remove_during_read():
        config.drive.rename(detached)
        return read()

    try:
        with monkeypatch.context() as patch:
            patch.setattr(fresh.songs.document, "read", remove_during_read)
            with pytest.raises(StudioError) as error:
                fresh.songs.catalog()
            assert error.value.status == 503 and "drive" in str(error.value).lower()
    finally:
        if detached.exists():
            detached.rename(config.drive)
    assert fresh.songs.read() == original


async def test_lost_reply_reopens_normalized_draft_despite_stale_mirror(config, fake_engine, monkeypatch):
    studio = Studio(config, fake_engine)
    initial = song()
    initial["arrangement"]["sections"][1]["lyrics"] = [
        {"text": "Fixture line", "start_bar": 1, "start_beat": 1},
    ]
    original = studio.songs.save({"revision": studio.songs.read()["revision"], "songs": [initial]})
    draft = deepcopy(original["songs"][0])
    draft["arrangement"]["sections"][0]["bars"] = 12
    draft["_reference_workspace"] = "stale-browser-value"
    write = edits.atomic_json

    def fail_mirror(path, value, **kwargs):
        if path == studio.songs.document.path:
            raise OSError("Compatibility copy unavailable")
        write(path, value, **kwargs)

    monkeypatch.setattr(edits, "atomic_json", fail_mirror)
    committed = await studio.command("songs", {
        "action": "save", "revision": original["revision"], "songs": [deepcopy(draft)],
    })
    assert "_reference_workspace" not in committed["songs"][0]
    assert committed["songs"][0]["arrangement"] != draft["arrangement"]
    recovered = await Studio(config, fake_engine).command("songs", {
        "action": "save-recover", "original": original["songs"][0], "song": draft,
    })
    assert recovered["saved"]
    assert recovered["library"]["songs"] == committed["songs"]
    assert recovered["library"]["revision"] == committed["revision"]


def test_unmounted_directory_does_not_masquerade_as_empty_drive(config, fake_engine):
    assert Studio(config, fake_engine).songs.catalog()["songs"] == []
    missing = Studio(replace(config, require_mount=True, drive_uuid="test"), fake_engine)
    with pytest.raises(StudioError) as error:
        missing.songs.catalog()
    assert error.value.status == 503
    assert not missing.storage.root.exists()
