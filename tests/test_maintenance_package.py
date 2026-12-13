"""Host maintenance must stay separate from the application and user data."""
import hashlib
import subprocess
import sys
import tarfile


def package(path):
    return subprocess.run([sys.executable, "-B", "scripts/package_appliance_maintenance.py", str(path)],
                          text=True, capture_output=True)


def test_maintenance_package_is_reproducible_allowlisted_and_verifiable(tmp_path):
    names = {"xr18-appliance.py", "xr18-recovery-api.py", "recovery/index.html",
             "xr18_history.py", "xr18_build.py", "xr18_support.py", "xr18-recovery.service",
             "xr18-recovery.conf", "recovery/recovery.js", "recovery/recovery.css"}
    outputs = [tmp_path / "first.tar", tmp_path / "second.tar"]
    for path in outputs:
        result = package(path)
        assert result.returncode == 0, result.stderr
        assert hashlib.sha256(path.read_bytes()).hexdigest() in result.stdout
        with tarfile.open(path) as archive:
            assert set(archive.getnames()) == names | {"SHA256SUMS"}
            assert all(member.isfile() for member in archive)
            records = archive.extractfile("SHA256SUMS").read().decode().splitlines()
            assert len(records) == len(names)
            for row in records:
                digest, name = row.split("  ")
                names_in_archive = archive.getnames()
                assert name in names and names_in_archive.count(name) == 1
                body = archive.extractfile(name).read()
                assert b"\r" not in body and hashlib.sha256(body).hexdigest() == digest
                if name.endswith(".py"):
                    compile(body, name, "exec")
    assert outputs[0].read_bytes() == outputs[1].read_bytes()


def test_packaging_refuses_to_overwrite(tmp_path):
    path = tmp_path / "previous.tar"
    path.write_bytes(b"previous")
    assert package(path).returncode != 0
    assert path.read_bytes() == b"previous"
