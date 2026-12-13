#!/usr/bin/env python3
"""Prepare locally built releases; never download or execute an uploaded bundle."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).parent))
import importlib.util
spec = importlib.util.spec_from_file_location("appliance_control", Path(__file__).with_name("appliance-control.py"))
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


RESEARCH_SCRIPTS = {
    'runner.py': 'song_cloud_runner.py',
    'workflow.py': 'song_cloud_workflow.py',
    'native_audio.py': 'song_native_audio.py',
    'native_research.py': 'song_native_research.py',
    'playability_trial.py': 'song_playability_trial.py',
    'cloud_playability.py': 'song_cloud_playability.py',
    'song_form_recovery.py': 'song_form_recovery.py',
    'song_lyric_repair.py': 'song_lyric_repair.py',
    'song_chord_fallback.py': 'song_chord_fallback.py',
}
INSTALLED_WORKER = control.BASE / 'cloud-analysis'


def stage_research_worker(source, studio):
    worker = studio / 'cloud-analysis'
    worker.mkdir(exist_ok=True)
    for name, script in RESEARCH_SCRIPTS.items():
        shutil.copy2(source / 'scripts' / script, worker / name)
    agent = source / 'agents' / 'song-verification'
    # Keep the installed agent instructions and their digest across an update.
    # Changing this file would make resumed jobs reconfigure the hosted agent.
    instructions = INSTALLED_WORKER / 'instructions.md'
    if instructions.exists():
        stat = instructions.stat()
        if instructions.is_symlink() or stat.st_uid != 0 or stat.st_mode & 0o022:
            raise ValueError('Installed research agent instructions must be owned by the administrator')
    else:
        instructions = agent / 'instructions.md'
    shutil.copy2(instructions, worker / 'instructions.md')
    shutil.copy2(agent / 'cloud-workflow.json', worker / 'workflow.json')
    shutil.copy2(source / 'scripts' / 'song_reconcile_metadata.py', studio / 'song_reconcile_metadata.py')

    # The Pi's local audio worker runs from the active Studio package.
    audio_tools = studio / 'audio_tools'
    audio_tools.mkdir(exist_ok=True)
    (audio_tools / '__init__.py').touch()
    for script in (
        'song_audio_music.py',
        'song_audio_separation.py',
        'song_audio_worker.py',
        'verify_song_audio.py',
    ):
        shutil.copy2(source / 'scripts' / script, audio_tools / script)


def stage_build_record(dest, source, files):
    helper = Path(__file__).resolve().parent / "recovery/xr18_build.py"
    if not helper.is_file():  # Older one-use bundles may ship only the release manager.
        helper = Path("/usr/local/libexec/xr18_build.py")
    spec = importlib.util.spec_from_file_location("xr18_build", helper)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    path = dest / "build.json"
    control.persist(path, build.build_record(dest.name, files, source))
    os.chown(path, 0, 0)
    path.chmod(0o644)  # Independent Recovery runs unprivileged, even with an installer umask of 077.
    files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()


def stage(source, name, label, package=None, *, research_worker=False, engine=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("Invalid release identifier")
    source = source.resolve()
    package = package or source / "studio"
    binary = engine or source / "build/xr18-engine"
    if not (package / "static/ui/index.html").is_file() or not binary.is_file():
        raise ValueError("Build the UI and native engine before staging")
    for item in [package, *package.rglob("*")]:
        if item.is_symlink():
            raise ValueError("Release source must not contain symlinks")
    if not control.RELEASES.exists():
        control.RELEASES.mkdir(mode=0o755)
        control.RELEASES.chmod(0o755)
    dest = control.RELEASES / name
    dest.mkdir(mode=0o755)  # Never overwrite an existing release.
    try:
        shutil.copytree(package, dest / "studio", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if research_worker:
            stage_research_worker(source, dest / 'studio')
        shutil.copy2(binary, dest / "xr18-engine")
        for path in (dest / "studio").rglob("*.py"):
            ast.parse(path.read_text())
        for path in [dest, *dest.rglob("*")]:
            os.chown(path, 0, 0)
            path.chmod(0o755 if path.is_dir() or path.name == "xr18-engine" else 0o644)
        files = {}
        for path in dest.rglob("*"):
            if path.is_file():
                with path.open("rb") as stream:
                    files[path.relative_to(dest).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
        stage_build_record(dest, source, files)
        control.persist(dest / "release.json", {"label": label, "files": files})
        control.verify_release(name)
    except BaseException:
        shutil.rmtree(dest)
        raise
    print(f"Prepared {name}. Select it in Setup when the recorder is idle.")


def install():
    config_path = Path("/etc/xr18-studio.toml")
    config_text = config_path.read_text()
    config = control.tomllib.loads(config_text)["studio"]
    with urllib.request.urlopen(f'http://127.0.0.1:{config.get("port",8080)}/api/status', timeout=5) as response:
        state = json.load(response)
    if state["state"] != "idle" or state.get("render", {}).get("state") in ("queued", "rendering"):
        raise ValueError("Stop transport and rendering before installing appliance controls")
    control.STATE.mkdir(exist_ok=True, mode=0o700)
    if not (control.BASE / "current").exists():
        packages = list((control.BASE / ".venv/lib").glob("python*/site-packages/studio"))
        if len(packages) != 1:
            raise ValueError("Cannot identify installed Python package")
        if not (control.RELEASES / "before-appliance").exists():
            stage(control.BASE, "before-appliance", "Previous installed release", packages[0])
        control.select_release("before-appliance")
        control.persist(control.STATE / "releases.json", {"current": "before-appliance", "previous": ""})
    # Keep a single durable backup of the installation's original service/config files.
    for name in ("xr18-web", "xr18-engine"):
        path = Path(f"/etc/systemd/system/{name}.service")
        backup = path.with_suffix(".service.before-appliance")
        if not backup.exists():
            shutil.copy2(path, backup)
        text = path.read_text()
        if name == "xr18-web":
            text = "\n".join(line for line in text.splitlines() if not line.startswith(("Requires=", "PartOf=", "RequiresMountsFor=", "WorkingDirectory=", "ExecStart=")))
            text = text.replace("[Service]", "[Service]\nWorkingDirectory=/opt/xr18-studio/current\nEnvironment=PYTHONDONTWRITEBYTECODE=1\nExecStart=/opt/xr18-studio/.venv/bin/python -m studio.web --config /etc/xr18-studio.toml")
        else:
            text = text.replace("/opt/xr18-studio/build/xr18-engine", "/opt/xr18-studio/current/xr18-engine")
        path.write_text(text + "\n")
    backup = config_path.with_suffix(".toml.before-appliance")
    if not backup.exists():
        shutil.copy2(config_path, backup)
    text, count = re.subn(r'^engine\s*=.*$', 'engine = "/opt/xr18-studio/current/xr18-engine"', config_text, flags=re.M)
    if count != 1:
        raise ValueError("Configuration must contain exactly one engine path")
    config_path.write_text(text)
    deploy = Path(__file__).parent
    Path("/usr/local/libexec").mkdir(exist_ok=True)
    shutil.copy2(deploy / "appliance-control.py", "/usr/local/libexec/xr18-appliance.py")
    os.chown("/usr/local/libexec/xr18-appliance.py", 0, 0)
    os.chmod("/usr/local/libexec/xr18-appliance.py", 0o644)
    for name in ("xr18-appliance.socket", "xr18-appliance.service"):
        shutil.copy2(deploy / name, Path("/etc/systemd/system") / name)
    control.run("systemctl", "daemon-reload")
    control.run("systemctl", "enable", "--now", "xr18-appliance.socket", "xr18-appliance.service")
    print("Appliance controls installed; current recording/audio processes were not restarted.")


def main():
    if os.geteuid() != 0:
        raise SystemExit("Run with sudo on the Pi")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("install")
    create = sub.add_parser("stage")
    create.add_argument("--source", type=Path, required=True)
    create.add_argument("--id", required=True)
    create.add_argument("--label", required=True)
    create.add_argument("--engine", type=Path)
    create.add_argument("--research-worker", action="store_true")
    activate = sub.add_parser("activate")
    activate.add_argument("id")
    args = parser.parse_args()
    if args.op == "install":
        install()
    elif args.op == "stage":
        stage(args.source, args.id, args.label, research_worker=args.research_worker, engine=args.engine)
    else:
        # Initial migration is administrator-only. Later updates use the app's idle guard.
        config = control.tomllib.loads(Path("/etc/xr18-studio.toml").read_text())["studio"]
        with urllib.request.urlopen(f'http://127.0.0.1:{config.get("port",8080)}/api/status', timeout=5) as response:
            status = json.load(response)
        if status["state"] != "idle" or status.get("soundcheck", {}).get("return_available") or status.get("render", {}).get("state") in ("queued", "rendering"):
            raise ValueError("Initial installation requires an idle recorder with live routing restored")
        control.switch_release(args.id)
        print("Release activated and recorder health checked")


if __name__ == "__main__":
    main()
