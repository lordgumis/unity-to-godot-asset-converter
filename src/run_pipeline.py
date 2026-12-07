import argparse
import sys
from pathlib import Path
from pathlib import PurePosixPath

from config import ARCH_TEXTURE_LIMIT, PROP_TEXTURE_LIMIT, configure
from safe_paths import path_exists, remove_tree, windows_long_path
from unpack_unity import find_packages, unpack
from optimize_for_godot import optimize
from process_blender_high_detail import process_package as process_high_detail_package


def package_name(path):
    return path.stem


def validate_high_detail_output(report, output, source_package):
    source_package = Path(source_package)
    source_models_dir = windows_long_path(source_package / "models")
    summary = report.get("summary", {})
    records = report.get("processed_models", [])
    source_models = [
        path for path in source_models_dir.rglob("*") if path.is_file()
    ]
    unsupported_models = [
        path for path in source_models if path.suffix.lower() != ".fbx"
    ]
    if unsupported_models:
        names = ", ".join(path.name for path in unsupported_models)
        raise RuntimeError(
            f"High-detail processing only supports FBX models; unprocessed models: {names}"
        )

    expected_sources = {
        path.relative_to(source_models_dir).as_posix() for path in source_models
    }
    reported_sources = {record.get("source_file") for record in records}
    if expected_sources != reported_sources:
        raise RuntimeError("The Blender report does not account for every source FBX model.")

    source_textures_dir = windows_long_path(source_package / "textures")
    output_textures_dir = windows_long_path(Path(output) / "textures")
    source_textures = {
        path.relative_to(source_textures_dir).as_posix()
        for path in source_textures_dir.rglob("*.png")
    } if source_textures_dir.is_dir() else set()
    output_textures = {
        path.relative_to(output_textures_dir).as_posix()
        for path in output_textures_dir.rglob("*.png")
    } if output_textures_dir.is_dir() else set()
    if source_textures != output_textures:
        raise RuntimeError("The final package is missing one or more processed PNG textures.")

    failed = summary.get("failed", 0)
    over_limit = summary.get("triangle_limit_exceeded", 0)
    statuses = {record.get("status") for record in records}
    failed_records = [record for record in records if record.get("status") == "failed"]
    over_limit_records = [
        record for record in records
        if record.get("status") == "processed_limit_exceeded"
    ]
    processed = [record for record in records if record.get("status") == "processed"]

    if failed or failed_records:
        raise RuntimeError(f"Blender failed to process {max(failed, len(failed_records))} model(s).")
    if over_limit or over_limit_records:
        raise RuntimeError(
            f"{max(over_limit, len(over_limit_records))} model(s) exceeded the high-detail triangle limit."
        )
    if statuses - {"processed", "skipped_demo_scene"}:
        raise RuntimeError("Blender report contains an unrecognized model status.")
    if summary.get("processed", 0) != len(processed):
        raise RuntimeError("The Blender report summary does not match its model records.")
    if not processed:
        if source_textures:
            return "assets_only"
        raise RuntimeError("No high-detail GLB models were successfully generated.")

    models_dir = windows_long_path(Path(output) / "models")
    for record in processed:
        filename = record.get("output_file", "")
        relative_output = PurePosixPath(filename.replace("\\", "/"))
        if (
            relative_output.is_absolute()
            or ".." in relative_output.parts
            or any(":" in part for part in relative_output.parts)
            or relative_output.suffix.lower() != ".glb"
        ):
            raise RuntimeError(f"Invalid GLB output recorded for {record.get('source_file')}.")
        model_output = models_dir.joinpath(*relative_output.parts)
        if not path_exists(model_output):
            raise RuntimeError(f"Expected GLB output was not found: {model_output}")
    return "models"


def remove_package_directory(path, expected_parent):
    target = Path(path).resolve()
    parent = Path(expected_parent).resolve()
    if target.parent != parent:
        raise ValueError(f"Refusing to remove a non-package directory: {target}")
    if path_exists(target):
        try:
            remove_tree(target)
        except OSError as exc:
            print(f"ERROR: could not remove intermediate folder {target}: {exc}")
            raise
        print(f"CLEANUP: removed {target}")
    else:
        print(f"CLEANUP: already absent {target}")


def remove_empty_stage_roots(config):
    for key in ("DIR_RAW", "DIR_READY"):
        root = Path(config[key])
        if root.is_dir() and not any(root.iterdir()):
            root.rmdir()
            print(f"CLEANUP: removed empty stage folder {root}")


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
    parser.add_argument("--no-glb", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-flip-normal-y", action="store_true")
    parser.add_argument("--pot", action="store_true")
    parser.add_argument("--arch-limit", type=int, default=ARCH_TEXTURE_LIMIT,
                        help="Max texture edge for architecture textures.")
    parser.add_argument("--prop-limit", type=int, default=PROP_TEXTURE_LIMIT,
                        help="Max texture edge for prop textures.")
    parser.add_argument(
        "--step-high-detail", "--step-blender", dest="step_high_detail",
        action="store_true",
        help="Run the high-detail stage on an existing stage 3 package (use --package).",
    )
    parser.add_argument("--package", help="Package name or stage 3 directory for --step-high-detail.")
    parser.add_argument("--blender-path", help="Override the detected Blender executable.")
    args = parser.parse_args()
    config = configure(args.root)

    if args.step_high_detail and not (args.batch_all or args.unity_file or args.ue_dir):
        if not args.package:
            parser.error("--step-high-detail requires --package when no source/batch option is given.")
        source = Path(args.package)
        if not source.is_dir():
            source = config["DIR_READY"] / args.package
        source = source.resolve()
        if source.parent != Path(config["DIR_READY"]).resolve():
            parser.error("--package must identify a direct child of the stage-3 directory.")
        completed = False
        try:
            report, output = process_high_detail_package(
                source, root=args.root, blender_path=args.blender_path
            )
            output_kind = validate_high_detail_output(report, output, source)
            completed = True
        finally:
            if not completed:
                print("ERROR: high-detail processing failed. Intermediate folders were retained.")
        print(f"Blender output: {output}")
        if output_kind == "assets_only":
            print(
                "SUCCESS: texture assets verified; this package has no transferable FBX models."
            )
        else:
            print(f"SUCCESS: high-detail GLBs verified: {report['summary']}")
        print("NOTE: Unity-specific VFX, particle systems and shaders are not converted.")
        remove_package_directory(source, config["DIR_READY"])
        remove_package_directory(config["DIR_RAW"] / source.name, config["DIR_RAW"])
        remove_empty_stage_roots(config)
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

    cleanup_targets = []
    failures = []
    for kind, source in jobs:
        print(f"Processing {kind}: {source}")
        if args.dry_run:
            print("dry-run: no changes; would generate stage 3 and high-detail stage 5")
            continue
        try:
            if kind == "unity":
                raw, _ = unpack(source, config["DIR_RAW"], args.force)
            else:
                raw = source
            args.no_glb = True
            manifest, stage3 = optimize(raw, config, args)
            texture_errors = [
                warning for warning in manifest["warnings"]
                if warning.startswith("Texture failed:")
            ]
            if texture_errors:
                raise RuntimeError(
                    "Texture processing failed: " + "; ".join(texture_errors)
                )
            print(f"Stage 3: {stage3}")
            print(f"Models: {len(manifest['models'])}")
            print(f"Textures: {len(manifest['textures'])}")

            report, output = process_high_detail_package(
                stage3, root=args.root, blender_path=args.blender_path
            )
            output_kind = validate_high_detail_output(report, output, stage3)
            if output_kind == "assets_only":
                print(f"SUCCESS: texture assets verified; no transferable FBX models: {output}")
            else:
                print(f"SUCCESS: high-detail GLBs verified: {output}")
            print(f"Blender summary: {report['summary']}")
            print("NOTE: Unity-specific VFX, particle systems and shaders are not converted.")
            cleanup_targets.append((stage3, config["DIR_READY"]))
            if kind == "unity":
                cleanup_targets.append((raw, config["DIR_RAW"]))
        except Exception as exc:
            failures.append((source, exc))
            print(
                f"ERROR: processing {source} did not complete successfully: {exc}. "
                "Intermediate folders were retained."
            )

    if not args.dry_run and not failures:
        for path, parent in cleanup_targets:
            remove_package_directory(path, parent)
        remove_empty_stage_roots(config)

    if failures:
        print(
            f"ERROR: {len(failures)} package(s) failed. "
            "Intermediate folders were retained for all processed packages."
        )
        detail = "; ".join(f"{source}: {exc}" for source, exc in failures)
        raise RuntimeError(
            f"{len(failures)} package(s) failed while other packages may have succeeded. {detail}"
        )


if __name__ == "__main__":
    main()
