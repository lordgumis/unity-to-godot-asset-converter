import argparse
import sys
from pathlib import Path

from config import configure
from unpack_unity import find_packages, unpack
from optimize_for_godot import optimize
from process_blender import process_package as process_blender_package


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
    parser.add_argument(
        "--step-blender", action="store_true",
        help="Run stage 4 on an existing stage 3 package (use --package).",
    )
    parser.add_argument("--package", help="Package name or stage 3 directory for --step-blender.")
    parser.add_argument("--blender-path", help="Override the detected Blender executable.")
    args = parser.parse_args()
    config = configure(args.root)

    if args.step_blender and not (args.batch_all or args.unity_file or args.ue_dir):
        if not args.package:
            parser.error("--step-blender requires --package when no source/batch option is given.")
        source = Path(args.package)
        if not source.is_dir():
            source = config["DIR_READY"] / args.package
        report, output = process_blender_package(
            source, root=args.root, blender_path=args.blender_path
        )
        print(f"Blender output: {output}")
        print(f"Summary: {report['summary']}")
        return

    jobs = []
    if args.unity_file:
        jobs.append(("unity", Path(args.unity_file).resolve()))
    if args.ue_dir:
        jobs.append(("ue", Path(args.ue_dir).resolve()))
    if args.batch_all:
        for p in find_packages(config):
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
        if args.batch_all or args.step_blender:
            stage3 = config["DIR_READY"] / raw.name
            report, post_blender = process_blender_package(
                stage3, root=args.root, blender_path=args.blender_path
            )
            print(f"Post-Blender output: {post_blender}")
            print(f"Blender summary: {report['summary']}")


if __name__ == "__main__":
    main()
