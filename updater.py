"""
DBFarmer - updates from the GitHub releases of the project.
Looks for a newer release, and installs it only when the user says yes.
Settings, recaptured images and logs are kept. The replaced files go to backup/.
https://github.com/Kaiokrr/DBFarmerV2

Run: python updater.py
"""

from __future__ import annotations

import collections
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import common
from common import APP_DIR, CONFIG_PATH, DEFAULT_CONFIG, PROJECT_URL, VERSION, logger

API_URL     = "https://api.github.com/repos/Kaiokrr/DBFarmerV2/releases/latest"
ARCHIVE_URL = PROJECT_URL + "/archive/refs/tags/{tag}.zip"
MAX_SIZE    = 80 * 1024 * 1024

BACKUP_DIR  = os.path.join(APP_DIR, "backup")
SHIPPED     = "images/shipped.json"         # fingerprints of the images that come with a version
UPDATED_ENV = "DBFARMER_UPDATED_FROM"       # tells the restarted program that it was just updated

Release = collections.namedtuple("Release", "version tag notes url")


class UpdateError(Exception):
    """Something the user can understand. Nothing was changed when it is raised."""


# ─────────────────────────────────────────────────────────────
#  LOOKING FOR A RELEASE
# ─────────────────────────────────────────────────────────────

def numbers(text: str):
    """'v2.1.0' -> (2, 1). None if there is no version in the text."""
    found = re.search(r"\d+(?:\.\d+)+", text or "")
    if not found:
        return None
    parts = [int(n) for n in found.group().split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_newer(candidate: str, current: str) -> bool:
    new, old = numbers(candidate), numbers(current)
    return bool(new and old and new > old)


def _open(url: str, timeout: float):
    request = urllib.request.Request(url, headers={"User-Agent": f"DBFarmer/{VERSION}",
                                                   "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(request, timeout=timeout)


def check(timeout: float = 5) -> Release | None:
    """The latest published release if it is newer than this version, else None."""
    try:
        with _open(API_URL, timeout) as answer:
            data = json.loads(answer.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:                   # no release published yet
            return None
        raise UpdateError("GitHub is busy, try again later" if e.code in (403, 429)
                          else f"GitHub answered with error {e.code}") from e
    except (OSError, ValueError) as e:
        logger.debug(f"Update check failed: {e}")
        raise UpdateError("GitHub cannot be reached") from e
    tag = str(data.get("tag_name") or "") if isinstance(data, dict) else ""
    if not is_newer(tag, VERSION):
        return None
    version = re.search(r"\d+(?:\.\d+)+", tag).group()
    return Release(version, tag, plain_notes(str(data.get("body") or "")),
                   f"{PROJECT_URL}/releases/tag/{urllib.parse.quote(tag)}")


def plain_notes(text: str) -> list:
    """Release notes as short plain lines, without Markdown."""
    lines = []
    for line in re.sub(r"<!--.*?-->|<[^>]+>|!\[[^\]]*\]\([^)]*\)", "", text, flags=re.S).splitlines():
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^\s*(?:#+|[-*+]|\d+\.|>)\s+(?:\[[ xX]\]\s*)?", "", line)
        line = re.sub(r"[*_`~]{1,3}(\S(?:.*?\S)?)[*_`~]{1,3}", r"\1", line).strip()
        if line and not re.fullmatch(r"[-=*_\s|:]+", line) and not line.lower().startswith("full changelog"):
            lines.append(line)
    return lines


# ─────────────────────────────────────────────────────────────
#  DOWNLOADING
# ─────────────────────────────────────────────────────────────

def download(release: Release, folder: str, say=lambda text: None):
    """Downloads and unpacks a release into an empty folder, then checks it."""
    say("Downloading")
    data = io.BytesIO()
    try:
        with _open(ARCHIVE_URL.format(tag=urllib.parse.quote(release.tag)), 20) as answer:
            while True:
                block = answer.read(65536)
                if not block:
                    break
                data.write(block)
                if data.tell() > MAX_SIZE:
                    raise UpdateError("The download is larger than expected")
                say(f"Downloading, {data.tell() / 1048576:.1f} MB")
    except (OSError, ValueError) as e:
        logger.debug(f"Update download failed: {e}")
        raise UpdateError("The download was interrupted") from e

    say("Checking the files")
    try:
        with zipfile.ZipFile(data) as archive:
            if sum(m.file_size for m in archive.infolist()) > MAX_SIZE * 3:
                raise UpdateError("The download is larger than expected")
            for member in archive.infolist():
                # GitHub puts everything in one folder: DBFarmerV2-2.1.1/...
                parts = member.filename.split("/")[1:]
                if member.is_dir() or not parts or not parts[-1]:
                    continue
                if any(p in ("", ".", "..") or re.search(r'[\\:*?"<>|]', p) for p in parts):
                    raise UpdateError("The download contains an unexpected file name")
                target = os.path.join(folder, *parts)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with archive.open(member) as source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
    except zipfile.BadZipFile as e:
        raise UpdateError("The download is damaged") from e

    found = version_in(folder)
    if not found or not os.path.exists(os.path.join(folder, "main.py")):
        raise UpdateError("This release does not contain the program")
    if numbers(found) != numbers(release.tag):
        raise UpdateError(f"This release is not ready yet: it still contains version {found}")
    for path in list_files(folder):
        if path.endswith(".py"):
            try:
                with open(os.path.join(folder, path), "rb") as f:
                    compile(f.read(), path, "exec")
            except (SyntaxError, ValueError) as e:
                raise UpdateError(f"{path} in this release is damaged") from e


def version_in(folder: str) -> str | None:
    """VERSION written in a copy of common.py, read without running it."""
    try:
        with open(os.path.join(folder, "common.py"), "r", encoding="utf-8") as f:
            found = re.search(r'^VERSION\s*=\s*"([^"]+)"', f.read(), re.M)
        return found.group(1) if found else None
    except (OSError, ValueError):
        return None


def list_files(folder: str) -> list:
    """Every file under a folder, as relative paths with forward slashes. Skips hidden ones."""
    files = []
    for base, folders, names in os.walk(folder):
        folders[:] = [d for d in folders if not d.startswith(".") and d != "__pycache__"]
        files += [os.path.relpath(os.path.join(base, n), folder).replace(os.sep, "/")
                  for n in names if not n.startswith(".")]
    return sorted(files)


# ─────────────────────────────────────────────────────────────
#  WHAT BELONGS TO THE USER
# ─────────────────────────────────────────────────────────────

def _json(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def fingerprint(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def is_users_image(path: str) -> bool:
    """True for an image the user captured, false for one that came with DBFarmer."""
    here = os.path.join(APP_DIR, *path.split("/"))
    if not os.path.exists(here):
        return False
    return fingerprint(here) != _json(os.path.join(APP_DIR, *SHIPPED.split("/"))).get(os.path.basename(path))


def merged_config(new_folder: str) -> dict | None:
    """
    The user's settings, except the ones left at their default, which take the new default.
    None if there is nothing to write.
    """
    mine, new = _json(CONFIG_PATH), _json(os.path.join(new_folder, "config.json"))
    if not mine or not new:
        return None
    result = dict(mine)
    # Slots and their anchor were measured together: they change together or not at all
    for group in [("team_slots", "team_anchor")] + [(k,) for k in new if k not in ("team_slots", "team_anchor")]:
        if all(k in mine and k in new and mine[k] == DEFAULT_CONFIG.get(k) for k in group):
            result.update({k: new[k] for k in group})
    return result if result != mine else None


# ─────────────────────────────────────────────────────────────
#  INSTALLING
# ─────────────────────────────────────────────────────────────

def _same_text(a: str, b: str) -> bool:
    try:
        with open(a, encoding="utf-8") as fa, open(b, encoding="utf-8") as fb:
            return fa.read().split() == fb.read().split()
    except (OSError, ValueError):
        return False


def _install_libraries(new_folder: str, say):
    wanted = os.path.join(new_folder, "requirements.txt")
    if not os.path.exists(wanted) or _same_text(wanted, os.path.join(APP_DIR, "requirements.txt")):
        return
    say("Installing libraries, this can take a minute")
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", wanted]
    for command in (pip, pip + ["--user"]):
        done = subprocess.run(command, capture_output=True, text=True, errors="replace")
        if done.returncode == 0:
            return
        logger.debug(f"pip failed: {done.stderr[-2000:]}")
    raise UpdateError("The new libraries could not be installed")


def install(new_folder: str, say=lambda text: None) -> list:
    """Replaces the program with the files of new_folder. Puts everything back if one of them fails."""
    if os.path.isdir(os.path.join(APP_DIR, ".git")):
        raise UpdateError("This folder is a git copy: update it with git pull")
    _install_libraries(new_folder, say)     # first: if it fails, the program is still untouched

    say("Installing")
    files, kept = [], []
    for path in list_files(new_folder):
        if path == "config.json":
            continue
        if path.startswith("images/") and path.endswith(".png") and is_users_image(path):
            kept.append(path)
            continue
        files.append(path)

    config = merged_config(new_folder)
    backup = os.path.join(BACKUP_DIR, VERSION)
    replaced, added = [], []
    try:
        shutil.rmtree(BACKUP_DIR, ignore_errors=True)
        for path in files + ["config.json"]:
            here = os.path.join(APP_DIR, *path.split("/"))
            if os.path.exists(here):
                safe = os.path.join(backup, *path.split("/"))
                os.makedirs(os.path.dirname(safe), exist_ok=True)
                shutil.copy2(here, safe)
        for path in files:
            here = os.path.join(APP_DIR, *path.split("/"))
            os.makedirs(os.path.dirname(here), exist_ok=True)
            (replaced if os.path.exists(here) else added).append(path)
            _copy(os.path.join(new_folder, *path.split("/")), here + ".new")
            os.replace(here + ".new", here)
        if config is not None:
            replaced.append("config.json")
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=4)
    except OSError as e:
        logger.debug(f"Update failed on a file: {e}")
        _put_back(backup, replaced, added)
        raise UpdateError("Windows refused to change the files. Move DBFarmer out of Documents or Desktop") from e
    return kept


def _copy(source: str, target: str):
    if not source.endswith(".bat"):
        shutil.copyfile(source, target)
        return
    with open(source, "rb") as f:           # Windows needs its own line endings in .bat files
        data = f.read().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    with open(target, "wb") as f:
        f.write(data)


def _put_back(backup: str, replaced: list, added: list):
    for path in replaced:
        here = os.path.join(APP_DIR, *path.split("/"))
        try:
            shutil.copyfile(os.path.join(backup, *path.split("/")), here)
        except OSError as e:
            logger.error(f"{path} could not be put back ({e}). A copy is in {backup}")
    for path in added:
        try:
            os.remove(os.path.join(APP_DIR, *path.split("/")))
        except OSError:
            pass
    for path in replaced + added:
        try:
            os.remove(os.path.join(APP_DIR, *path.split("/")) + ".new")
        except OSError:
            pass


def update(release: Release, say=lambda text: None) -> list:
    """Downloads and installs a release. Returns the user's own images, which were kept."""
    if os.path.isdir(os.path.join(APP_DIR, ".git")):
        raise UpdateError("This folder is a git copy: update it with git pull")
    folder = tempfile.mkdtemp(prefix="dbfarmer_")
    try:
        download(release, folder, say)
        kept = install(folder, say)
    except OSError as e:
        raise UpdateError(f"The update failed: {e}") from e
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    logger.info(f"Updated from {VERSION} to {release.version}. The previous files are in backup")
    if kept:
        logger.info(f"Your own images were kept: {', '.join(os.path.basename(k) for k in kept)}")
    return kept


def restart(script: str) -> int:
    """Runs the updated program and waits for it, so that it keeps this console."""
    env = dict(os.environ, **{UPDATED_ENV: VERSION})
    return subprocess.call([sys.executable, os.path.join(APP_DIR, script)], env=env)


def just_updated_from() -> str | None:
    """The previous version, once, right after an update."""
    return os.environ.pop(UPDATED_ENV, None)


# ─────────────────────────────────────────────────────────────
#  IN THE CONSOLE  (works even if the interface does not)
# ─────────────────────────────────────────────────────────────

def main() -> int:
    common.setup_logging("WARNING")
    print(f"\n  DBFarmer {VERSION}. Looking for updates...")
    try:
        release = check(timeout=10)
        if release is None:
            print("  You have the latest version.")
            return 0
        print(f"\n  Version {release.version} is available.\n")
        for line in release.notes[:12]:
            print(f"    {line}")
        print(f"\n  {release.url}\n")
        if input("  Update now? (y/n): ").strip().lower() not in ("y", "yes", "o", "oui"):
            print("  Nothing was changed.")
            return 0
        last = []

        def say(text):
            step = text.split(",")[0]
            if step not in last:
                last.append(step)
                print(f"  {step}...")
        kept = update(release, say)
    except UpdateError as e:
        print(f"\n  {e}.\n  Nothing was changed.")
        return 1
    print(f"\n  DBFarmer is now in version {release.version}.")
    if kept:
        print(f"  Your own images were kept: {', '.join(os.path.basename(k) for k in kept)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit(1)
