import argparse
import hashlib
import json
import tarfile
from pathlib import Path

from config import (IGNORE_EXTS, SKIP_FOLDERS, configure)
from safe_paths import safe_relative_path, windows_long_path


def sha256(path):
    h = hashlib.sha256()
    with open(windows_long_path(path), "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def package_name(path):
    return path.stem


def pass_index(tar, output, guid_index):
    for member in tar:
        posix = member.name.replace("\\", "/")
        marker = "/pathname"
        if not posix.endswith(marker) or not member.isfile():
            continue
        parts = posix.split("/")
        if len(parts) < 2:
            continue
        guid = parts[-2]
        f = tar.extractfile(member)
        if f is None:
            continue
        pathname = f.readline().decode("utf-8", "replace").strip("\r\n")
        guid_index[guid] = pathname


def should_skip(pathname):
    parts = [p.lower() for p in Path(pathname.replace("\\", "/")).parts]
    if any(p in SKIP_FOLDERS for p in parts):
        return True
    suffix = Path(pathname).suffix.lower()
    return suffix == ".meta" or suffix in IGNORE_EXTS


def unpack(package, raw_root, force=False):
    package = Path(package).resolve()
    raw_root = Path(raw_root)
    output = raw_root / package_name(package)
    output.mkdir(parents=True, exist_ok=True)
    hash_value = sha256(package)
    done = output / ".done"
    if not force and done.exists():
        try:
            if json.loads(done.read_text(encoding="utf-8")).get("sha256") == hash_value:
                return output, False
        except (json.JSONDecodeError, OSError):
            pass

    guid_index = {}
    with tarfile.open(windows_long_path(package), "r:*") as tar:
        pass_index(tar, output, guid_index)
        (output / "guid_index.json").write_text(
            json.dumps(guid_index, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tar = tarfile.open(windows_long_path(package), "r:*")
        try:
            for member in tar:
                posix = member.name.replace("\\", "/")
                if not posix.endswith("/asset") or not member.isfile():
                    continue
                parts = posix.split("/")
                guid = parts[-2]
                pathname = guid_index.get(guid)
                if not pathname or should_skip(pathname):
                    continue
                rel = safe_relative_path(pathname)
                if rel is None:
                    continue
                dest = output / str(rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    continue
                with open(windows_long_path(dest), "wb") as target:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        target.write(chunk)
        finally:
            tar.close()

    done.write_text(json.dumps({"sha256": hash_value, "version": "1.0.0"}), encoding="utf-8")
    return output, True


def find_packages(config):
    found = []
    cache = config["UNITY_CACHE_DIR"]
    if cache.exists():
        found.extend(p for p in cache.rglob("*.unitypackage") if p.is_file())
    for base in (config["DIR_UNITY"],):
        if base.exists():
            found.extend(p for p in base.rglob("*.unitypackage") if p.is_file())
    return sorted(set(found), key=lambda p: str(p).lower())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file")
    parser.add_argument("--all-cache", action="store_true")
    parser.add_argument("--root")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    config = configure(args.root)

    packages = [Path(args.file).resolve()] if args.file else find_packages(config) if args.all_cache else []
    for package in packages:
        output, changed = unpack(package, config["DIR_RAW"], args.force)
        print(f"{'processed' if changed else 'skipped'}: {package} -> {output}")


if __name__ == "__main__":
    main()
