"""Updates a copy of the program from a pretend GitHub.   python tests/test_update.py"""

import contextlib
import hashlib
import http.server
import io
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import updater                          # noqa: E402
from common import DEFAULT_CONFIG, VERSION      # noqa: E402

logging.getLogger("DBFarmer").setLevel(logging.CRITICAL)
SKIP = shutil.ignore_patterns(".git", "logs", "__pycache__", "backup")


def program_files():
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(ROOT, folder + "/p", ignore=SKIP)
        return {p: open(os.path.join(folder, "p", p), "rb").read() for p in updater.list_files(folder + "/p")}


def pack(files, top="DBFarmerV2-9.9.9/"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(top, "")
        for path, content in files.items():
            z.writestr(top + path, content)
    return data.getvalue()


def new_version(number="9.9.9", **changes):
    files = program_files()
    files["common.py"] = re.sub(rb'^VERSION(\s*)= "[^"]+"', b'VERSION = "%s"' % number.encode(), files["common.py"], flags=re.M)
    files.update({k: v for k, v in changes.pop("files", {}).items()})
    return files


def tree(folder):
    """Fingerprint of everything in a folder, backup aside."""
    found = {}
    for base, _, names in os.walk(folder):
        for n in names:
            path = os.path.relpath(os.path.join(base, n), folder)
            if not path.startswith("backup"):
                found[path] = hashlib.sha256(open(os.path.join(base, n), "rb").read()).hexdigest()
    return found


@contextlib.contextmanager
def github(archive=b"", tag="v9.9.9", status=200, body="## New\n- **Faster** [bot](http://x)\n"):
    """An installed copy of the program, and a server that plays the part of GitHub."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            api = self.path == "/latest"
            data = json.dumps({"tag_name": tag, "body": body}).encode() if api else archive
            self.send_response(status if api else 200)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = tempfile.mkdtemp()
    app = os.path.join(folder, "DBFarmer é")
    shutil.copytree(ROOT, app, ignore=SKIP)
    saved = {k: getattr(updater, k) for k in ("APP_DIR", "BACKUP_DIR", "CONFIG_PATH", "API_URL", "ARCHIVE_URL")}
    updater.APP_DIR, updater.BACKUP_DIR = app, os.path.join(app, "backup")
    updater.CONFIG_PATH = os.path.join(app, "config.json")
    updater.API_URL = f"http://127.0.0.1:{server.server_port}/latest"
    updater.ARCHIVE_URL = f"http://127.0.0.1:{server.server_port}/{{tag}}.zip"
    try:
        yield app
    finally:
        for k, v in saved.items():
            setattr(updater, k, v)
        server.shutdown()
        shutil.rmtree(folder)


def write(app, path, data):
    with open(os.path.join(app, path), "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def read(app, path):
    with open(os.path.join(app, path), "rb") as f:
        return f.read()


def test_versions():
    newer = [("v2.1.1", "2.1.0"), ("2.2", "2.1.9"), ("v2.10.0", "2.9.0"), ("v3.0.0", "2.1.0")]
    assert all(updater.is_newer(a, b) and not updater.is_newer(b, a) for a, b in newer)
    assert not updater.is_newer("v2.1", "2.1.0") and not updater.is_newer("DBFarmerV2", "2.1.0") and not updater.is_newer("", "2.1.0")


def test_check():
    with github():
        found = updater.check()
        assert found.version == "9.9.9" and found.notes == ["New", "Faster bot"], found
    for options in (dict(tag="v" + VERSION), dict(tag="v2.0.1"), dict(tag="DBFarmerV2"), dict(status=404)):
        with github(**options):
            assert updater.check() is None, options
    with github(status=500):
        refused(updater.check)
    updater.API_URL, saved = "http://127.0.0.1:9/latest", updater.API_URL
    refused(updater.check)
    updater.API_URL = saved


def refused(action, *args):
    try:
        action(*args)
    except updater.UpdateError as e:
        return str(e)
    raise AssertionError("an UpdateError was expected")


def test_update_keeps_what_is_yours():
    new_defaults = dict(DEFAULT_CONFIG, confidence=0.7, click_delay=0.4, brand_new=1,
                        team_slots=[{"x": 1, "y": 1}], team_anchor={"x": 2, "y": 2})
    files = new_version(files={"config.json": json.dumps(new_defaults).encode(), "images/yes.png": b"new yes",
                               "images/no.png": b"new no", "images/extra.png": b"new image", "extra.py": b"x = 1\n",
                               "start.bat": b"@echo off\necho hi\n"})
    with github(pack(files)) as app:
        mine = dict(DEFAULT_CONFIG, confidence=0.8, pause_key="F9")
        write(app, "config.json", json.dumps(mine))
        write(app, "images/no.png", b"my own no")
        write(app, "images/images.json", '{"no.png": 1440}')
        os.makedirs(app + "/logs")
        write(app, "logs/a.log", "log")
        old_main = read(app, "main.py")
        steps = []
        kept = updater.update(updater.check(), steps.append)
        config = json.loads(read(app, "config.json"))
        assert updater.version_in(app) == "9.9.9"
        assert kept == ["images/no.png"] and read(app, "images/no.png") == b"my own no"
        assert read(app, "images/yes.png") == b"new yes" and read(app, "extra.py") == b"x = 1\n"
        assert config["confidence"] == 0.8 and config["pause_key"] == "F9", "changed by the user: kept"
        assert config["click_delay"] == 0.4 and config["team_slots"] == [{"x": 1, "y": 1}], "never changed: new default"
        assert read(app, "start.bat") == b"@echo off\r\necho hi\r\n"
        assert read(app, "logs/a.log") == b"log" and read(app, "images/images.json")
        assert read(app, f"backup/{VERSION}/main.py") == old_main
        assert read(app, f"backup/{VERSION}/config.json") == json.dumps(mine).encode()
        assert not [p for p in tree(app) if p.endswith(".new")] and "Installing" in steps


def test_measured_slots_stay_together():
    new = dict(DEFAULT_CONFIG, team_slots=[{"x": 1, "y": 1}], team_anchor={"x": 2, "y": 2})
    with github(pack(new_version(files={"config.json": json.dumps(new).encode()}))) as app:
        write(app, "config.json", json.dumps(dict(DEFAULT_CONFIG, team_slots=[{"x": 5, "y": 5}])))
        updater.update(updater.check())
        config = json.loads(read(app, "config.json"))
        assert config["team_slots"] == [{"x": 5, "y": 5}] and config["team_anchor"] == DEFAULT_CONFIG["team_anchor"]


def test_bad_releases_change_nothing():
    good = pack(new_version())
    bad = {
        "still the old version": pack(program_files()),
        "cut in half": good[:len(good) // 2],
        "not a zip": b"<html>oops</html>",
        "empty": pack({}),
        "broken python": pack(new_version(files={"bot.py": b"def oops(:\n"})),
        "escapes the folder": pack(new_version(files={"../../evil.py": b"x"})),
        "drive letter": pack(new_version(files={"C:/evil.py": b"x"})),
    }
    for name, archive in bad.items():
        with github(archive) as app:
            before = tree(app)
            refused(updater.update, updater.check())
            assert tree(app) == before, name


def test_failure_half_way_puts_everything_back():
    with github(pack(new_version(files={"extra.py": b"x = 1\n"}))) as app:
        write(app, "config.json", json.dumps(DEFAULT_CONFIG))
        before, real, count = tree(app), os.replace, []

        def replace(a, b):
            count.append(b)
            if len(count) == 8:
                raise PermissionError("blocked")
            real(a, b)
        os.replace = replace
        try:
            refused(updater.update, updater.check())
        finally:
            os.replace = real
        assert len(count) == 8 and tree(app) == before


def test_libraries_fail_first():
    with github(pack(new_version(files={"requirements.txt": b"this-does-not-exist-dbfarmer\n"}))) as app:
        before, real = tree(app), updater.subprocess.run
        updater.subprocess.run = lambda *a, **k: type("R", (), {"returncode": 1, "stderr": "no"})
        try:
            refused(updater.update, updater.check())
        finally:
            updater.subprocess.run = real
        assert tree(app) == before


def test_git_copy_is_left_alone():
    with github(pack(new_version())) as app:
        os.makedirs(app + "/.git")
        before = tree(app)
        assert "git pull" in refused(updater.update, updater.check())
        assert tree(app) == before


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok  ", name)
