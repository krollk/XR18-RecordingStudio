import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def quick_start():
    path = Path(__file__).resolve().parents[1] / 'deploy' / 'quick-start.py'
    spec = importlib.util.spec_from_file_location('studio_quick_start', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def volume(path, filesystem='ext4', uuid='recordings', mount=None):
    return {'path': path, 'type': 'part', 'size': '1T', 'fstype': filesystem,
            'uuid': uuid, 'label': None, 'mountpoints': [mount]}


def test_drive_picker_excludes_the_whole_boot_disk(quick_start):
    removable = volume('/dev/sda1')
    devices = [
        {'path': '/dev/mmcblk0', 'type': 'disk', 'children': [
            volume('/dev/mmcblk0p1', 'vfat', 'boot', '/boot/firmware'),
            volume('/dev/mmcblk0p2', uuid='root', mount='/'),
            volume('/dev/mmcblk0p3', uuid='extra'),
        ]},
        {'path': '/dev/sda', 'type': 'disk', 'children': [removable]},
        volume('/dev/sdb1', 'exfat'),
        volume('/dev/sdc1', mount='/media/other'),
    ]

    assert quick_start.recording_volumes(devices) == [removable]


def test_selects_the_only_address_and_xr18_after_drive_confirmation(quick_start, monkeypatch):
    monkeypatch.setattr(quick_start, 'probe', lambda program, *args, **kwargs: {
        'lsblk': '{"blockdevices":[{"type":"part","path":"/dev/sda1","uuid":"abc-123","fstype":"ext4","size":"1T","mountpoints":[null]}]}',
        'ip': '[{"ifname":"eth0","addr_info":[{"scope":"global","local":"192.168.1.25"}]}]',
        'arecord': 'hw:CARD=BuiltIn,DEV=0\nhw:CARD=X18XR18,DEV=0\n',
    }[program])
    monkeypatch.setattr(quick_start.socket, 'gethostname', lambda: 'studio-pi')
    answers = []

    def confirm(prompt):
        answers.append(prompt)
        return '1'

    monkeypatch.setattr('builtins.input', confirm)

    args = quick_start.choose_install_inputs()

    assert len(answers) == 1
    assert args == {'drive_uuid': 'abc-123', 'address': '192.168.1.25',
                    'hostname': 'studio-pi.local', 'device': 'hw:CARD=X18XR18,DEV=0', 'mixer_ip': ''}


def test_cancelling_drive_selection_never_picks_a_default(quick_start, monkeypatch):
    monkeypatch.setattr('builtins.input', lambda _: '')

    with pytest.raises(EOFError):
        quick_start.choose('recording drive', ['/dev/sda1'], confirm=True)


def test_resume_uses_installer_checkpoint_without_redetecting(quick_start, monkeypatch):
    original = {'drive_uuid': 'abc-123', 'address': '192.168.1.25',
                'hostname': 'studio-pi.local', 'device': 'hw:CARD=XR18,DEV=0', 'mixer_ip': ''}
    monkeypatch.setattr(quick_start.os, 'geteuid', lambda: 0, raising=False)
    monkeypatch.setattr(quick_start, 'saved_inputs', lambda: original)
    monkeypatch.setattr(quick_start, 'choose_install_inputs', lambda: pytest.fail('Redetected hardware'))
    calls = []
    monkeypatch.setattr(quick_start.os, 'execv', lambda *args: calls.append(args))

    quick_start.main()

    assert calls[0][1][2:] == [
        '--drive-uuid', 'abc-123', '--address', '192.168.1.25', '--hostname', 'studio-pi.local',
        '--device', 'hw:CARD=XR18,DEV=0', '--mixer-ip', '',
    ]
