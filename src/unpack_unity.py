import argparse
import hashlib
import json
import tarfile
from pathlib import Path

from config import (IGNORE_EXTS, PIPELINE_VERSION, SKIP_FOLDERS, configure, package_slug)
from safe_paths import (
    ensure_directory, path_exists, read_text, safe_relative_path,
    windows_long_path, write_text,
)


def sha256(path):
    h = hashlib.sha256()
    with open(windows_long_path(path), "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def package_name(path):
    return path.stem


def pass_index(tar, guid_index):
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
    original_name = package_name(package)
    folder_name = package_slug(original_name)
    output = raw_root / folder_name
    if path_exists(output):
        existing_name = None
        done_meta = output / ".done"
        if path_exists(done_meta):
            try:
                existing_name = json.loads(read_text(done_meta)).get("original_name")
            except (json.JSONDecodeError, OSError):
                existing_name = None
        if existing_name and existing_name != original_name:
            digest = hashlib.sha1(original_name.encode("utf-8")).hexdigest()[:6]
            folder_name = f"{folder_name}_{digest}"
            output = raw_root / folder_name
    ensure_directory(output)
    hash_value = sha256(package)
    done = output / ".done"
    if not force and path_exists(done):
        try:
            if json.loads(read_text(done)).get("sha256") == hash_value:
                return output, False
        except (json.JSONDecodeError, OSError):
            pass

    guid_index = {}
    with tarfile.open(windows_long_path(package), "r:*") as tar:
        pass_index(tar, guid_index)
    write_text(
        output / "guid_index.json",
        json.dumps(guid_index, ensure_ascii=False, indent=2),
    )
    with tarfile.open(windows_long_path(package), "r:*") as tar:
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
            ensure_directory(dest.parent)
            source = tar.extractfile(member)
            if source is None:
                continue
            with open(windows_long_path(dest), "wb") as target:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    target.write(chunk)

    write_text(done, json.dumps({
        "sha256": hash_value,
        "version": PIPELINE_VERSION,
        "original_name": original_name,
    }))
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
