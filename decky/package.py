"""Assemble the Decky archive from the panel and pinned upstream controller."""

import hashlib
import os
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
NAME = "Decky Sunshine"
BASE = "https://raw.githubusercontent.com/s0t7x/decky-sunshine/7e69ff312a830dfa1b4fe577d8ae11170fddd5d5"
UPSTREAM = {
    "main.py": ("py_modules/decky_sunshine.py", "a3c6559c1bbbd2b8aca429d903d8afe01385f150db8fc677bde9fc772eacf16c"),
    "py_modules/sunshine.py": ("py_modules/sunshine.py", "123949330c457bf662507b94b7e357a46e5a6ae1eb8bea15baaadd99158463b7"),
    "LICENSE": ("LICENSE", "3ed5e494b31884a916d68082c54aff9ad0e9502639a0fb5a9fb8c8afc61b9893"),
}


def upstream_files():
    source = Path(os.getenv("DECKY_SUNSHINE_SOURCE", BUILD / "upstream"))
    for filename, (destination, expected) in UPSTREAM.items():
        path = source / filename
        if path.exists():
            data = path.read_bytes()
        else:
            with urlopen(f"{BASE}/{filename}", timeout=25) as response:
                data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected upstream version of {filename}")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        yield destination, data


def main():
    BUILD.mkdir(exist_ok=True)
    archive = BUILD / f"{NAME}.zip"
    pending = archive.with_suffix(".part")
    try:
        with ZipFile(pending, "w", compression=ZIP_DEFLATED) as package:
            for destination, data in upstream_files():
                package.writestr(f"{NAME}/{destination}", data)
            for filename in ("main.py", "plugin.json", "package.json", "README.md", "dist/index.js",
                             "py_modules/panel_host.py", "py_modules/panel_settings.py"):
                package.write(ROOT / filename, f"{NAME}/{filename}")
            package.write(ROOT.parent / "helpers/config_merge.py", f"{NAME}/py_modules/svd_merge.py")
            package.write(ROOT.parent / "LICENSE", f"{NAME}/LICENSE.panel")
            package.write(ROOT.parent / "payload/vd-connect.sh", f"{NAME}/assets/vd-connect.sh")
        with ZipFile(pending) as package:
            if package.testzip():
                raise ValueError("Invalid Decky archive")
        pending.replace(archive)
    finally:
        pending.unlink(missing_ok=True)
    print(archive)


if __name__ == "__main__":
    main()
