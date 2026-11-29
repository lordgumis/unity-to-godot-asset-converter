import argparse
import sys
from pathlib import Path

from config import configure
from unpack_unity import unpack
from optimize_for_godot import optimize


def package_name(path):
    return path.stem


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--unity-file")
    parser.add_argument("--ue-dir")
    parser.add_argument("--batch-all", action="store_true")
    parser.add_argument("--root")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--lod", type=int, default=1)
    parser.add_argument("--keep-lod0", action="store_true")
    parser.add_argument("--no-glb", action="store_true")
    parser.add_argument("--emit-tres", action="store_true")
    parser.add_argument("--no-flip-normal-y", action="store_true")
    parser.add_argument("--repack-orm", dest="repack_orm", action="store_true", default=True)
    parser.add_argument("--no-repack-orm", dest="repack_orm", action="store_false")
    parser.add_argument("--pot", action="store_true")
    args = parser.parse_args()
    config = configure(args.root)

    jobs = []
    if args.unity_file:
        jobs.append(("unity", Path(args.unity_file).resolve()))
    if args.ue_dir:
        jobs.append(("ue", Path(args.ue_dir).resolve()))
    if args.batch_all:
        for p in config["DIR_UNITY"].rglob("*.unitypackage") if config["DIR_UNITY"].exists() else []:
            jobs.append(("unity", p))
        for d in config["DIR_UNREAL"].iterdir() if config["DIR_UNREAL"].exists() else []:
            if d.is_dir():
                jobs.append(("ue", d))

    for kind, source in jobs:
        print(f"Processing {kind}: {source}")
        if args.dry_run:
            print("dry-run: no changes")
            continue
        if kind == "unity":
            raw, _ = unpack(source, config["DIR_RAW"], args.force)
        else:
            raw = source
        manifest, output = optimize(raw, config, args)
        print(f"Output: {output}")
        print(f"Models: {len(manifest['models'])}")
        print(f"Textures: {len(manifest['textures'])}")
        print(f"Disk saved: {manifest['disk_bytes_saved']} bytes")
        print(f"Preview: {', '.join(manifest['preview_sheets']) or 'none'}")
        for warning in manifest["warnings"]:
            print(f"WARNING: {warning}")


if __name__ == "__main__":
    main()
