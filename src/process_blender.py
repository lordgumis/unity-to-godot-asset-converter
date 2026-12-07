import json
import subprocess
import tempfile
from pathlib import Path

from config import (
    DEMO_SCENE_TRIS_THRESHOLD,
    MAX_TRIS_ARCHITECTURE,
    MAX_TRIS_PROPS,
    configure,
    find_blender,
    package_slug,
)
from safe_paths import (
    copy_file, ensure_directory, file_size, move_file, path_exists, read_text,
    remove_file, unique_name, write_text,
)


def blender_version(blender):
    result = subprocess.run(
        [str(blender), "--background", "--factory-startup", "--python-expr",
         "import bpy; print('BLENDER_VERSION=' + bpy.app.version_string)"],
        capture_output=True, text=True,
    )
    for line in result.stdout.splitlines():
        if line.startswith("BLENDER_VERSION="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError(
        "Could not read Blender version. "
        f"Blender exited with status {result.returncode}: {result.stderr[-2000:]}"
    )


def copy_support_files(source, output):
    """Copy optimized textures and preview sheets into the stage-5 package."""
    source = Path(source)
    output = Path(output)
    textures_out = output / "textures"
    ensure_directory(textures_out)
    source_textures = source / "textures"
    used_names = set()
    if source_textures.is_dir():
        for texture in source_textures.rglob("*.png"):
            copy_file(texture, textures_out / unique_name(texture.name, used_names))
    for preview in source.glob("preview_sheet*.png"):
        copy_file(preview, output / preview.name)


def process_package(
    source,
    root=None,
    blender_path=None,
    limit=None,
    skip_existing=False,
    output_dir_key="DIR_HIGH_DETAIL",
    max_tris_architecture=MAX_TRIS_ARCHITECTURE * 3,
    max_tris_props=MAX_TRIS_PROPS * 3,
    profile="high_detail_3x",
):
    source = Path(source).resolve()
    config = configure(root)
    ready_root = config["DIR_READY"].resolve()
    try:
        source.relative_to(ready_root)
    except ValueError as exc:
        raise ValueError(
            f"Stage 5 accepts inputs only from the stage-3 directory: {ready_root}"
        ) from exc
    if not source.is_dir() or not (source / "models").is_dir():
        raise FileNotFoundError(f"Stage 3 package with a models folder was not found: {source}")

    source_models_dir = source / "models"

    def relative_model_path(model):
        return model.relative_to(source_models_dir).as_posix()

    all_models = sorted(
        (p for p in source_models_dir.rglob("*.fbx") if p.is_file()),
        key=lambda p: (-file_size(p), relative_model_path(p).lower()),
    )
    model_output_names = {}
    used_output_names = set()
    for model in all_models:
        model_output_names[relative_model_path(model)] = unique_name(
            f"{model.stem}.glb", used_output_names
        )
    models = all_models
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be a positive integer.")
        models = all_models[:limit]

    blender = None
    if models:
        if blender_path and not Path(blender_path).is_file():
            raise FileNotFoundError(f"Blender executable does not exist: {blender_path}")
        blender = find_blender(blender_path) if blender_path else config["BLENDER_EXE"]
        if not blender:
            raise FileNotFoundError(
                "Blender was not found. Install Blender 5.3, set BLENDER_EXE, "
                "or pass --blender-path."
            )

    output = config[output_dir_key] / package_slug(source.name)
    models_out = output / "models"
    aggregate_report_path = output / "blender_optimization_report.json"
    ensure_directory(models_out)
    copy_support_files(source, output)

    current_blender_version = blender_version(blender) if models else None
    records_by_name = {}
    if skip_existing and path_exists(aggregate_report_path):
        previous = json.loads(read_text(aggregate_report_path))
        expected_limits = {
            "architecture_triangles": max_tris_architecture,
            "props_triangles": max_tris_props,
            "demo_scene_triangles": DEMO_SCENE_TRIS_THRESHOLD,
        }
        if (
            previous.get("source_directory") == str(source)
            and previous.get("blender_version") == current_blender_version
            and previous.get("profile") == profile
            and previous.get("limits") == expected_limits
        ):
            for record in previous.get("processed_models", []):
                name = record.get("source_file")
                model = next(
                    (p for p in models if relative_model_path(p) == name),
                    None,
                )
                if model is None or file_size(model) != record.get("original_size_bytes"):
                    continue
                relative_output = model_output_names[relative_model_path(model)]
                output_model = models_out / relative_output
                status = record.get("status")
                if status in {"processed", "processed_limit_exceeded"} and not path_exists(output_model):
                    continue
                if status not in {
                    "processed", "processed_limit_exceeded", "skipped_demo_scene"
                }:
                    continue
                cached_record = dict(record)
                cached_record["source_file"] = relative_model_path(model)
                cached_record["output_file"] = relative_output
                records_by_name[relative_model_path(model)] = cached_record

    worker = Path(__file__).with_name("blender_worker.py")
    pending = [
        model for model in models
        if relative_model_path(model) not in records_by_name
    ]
    for index, model in enumerate(pending):
        relative_source = relative_model_path(model)
        output_name = model_output_names[relative_source]
        output_model = models_out / output_name
        ensure_directory(output_model.parent)
        with tempfile.TemporaryDirectory(
            prefix="unity_to_godot_blender_", dir=str(config[output_dir_key])
        ) as temp_dir:
            report_path = Path(temp_dir) / "worker-report.json"
            # Blender cannot write past MAX_PATH, so it exports to a short temp
            # path and Python moves the result to the deep destination.
            temp_output = Path(temp_dir) / "export.glb"
            command = [
                str(blender), "--background", "--factory-startup",
                "--python", str(worker), "--",
                str(model), str(temp_output), str(report_path),
                str(max_tris_architecture), str(max_tris_props),
                str(DEMO_SCENE_TRIS_THRESHOLD),
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if not path_exists(report_path):
                record = {
                    "source_file": relative_source,
                    "output_file": output_name,
                    "original_triangles": None,
                    "target_triangles": None,
                    "original_size_bytes": file_size(model),
                    "target_size_bytes": 0,
                    "skipped_demo_scene": False,
                    "status": "failed",
                    "error": result.stderr[-4000:] or result.stdout[-4000:] or
                             f"Blender exited with status {result.returncode} without writing a report.",
                }
            else:
                record = json.loads(read_text(report_path))
                record["source_file"] = relative_source
                record["output_file"] = output_name
                if result.returncode != 0 and record.get("status") != "failed":
                    record["status"] = "failed"
                    record["error"] = result.stderr[-4000:]
            if record.get("status") in {"processed", "processed_limit_exceeded"}:
                if path_exists(temp_output):
                    move_file(temp_output, output_model)
                    record["target_size_bytes"] = file_size(output_model)
                else:
                    record["status"] = "failed"
                    record["error"] = (
                        record.get("error")
                        or "Blender reported success but did not write a GLB file."
                    )
            elif path_exists(output_model):
                remove_file(output_model)
        records_by_name[relative_source] = record
        print(f"[{index + 1}/{len(pending)}] {relative_source}: {record['status']}")

    records = [records_by_name[relative_model_path(model)] for model in models]
    report = {
        "profile": profile,
        "blender_version": current_blender_version,
        "source_directory": str(source),
        "output_directory": str(output),
        "limits": {
            "architecture_triangles": max_tris_architecture,
            "props_triangles": max_tris_props,
            "demo_scene_triangles": DEMO_SCENE_TRIS_THRESHOLD,
        },
        "skip_policy": (
            "Skip only models with explicit demo/example/showcase/overview/scene/map/"
            "collection filename tokens; the triangle threshold is informational."
        ),
        "processed_model_count": len(records),
        "processed_models": records,
        "summary": {
            "processed": sum(
                r.get("status") in {"processed", "processed_limit_exceeded"} for r in records
            ),
            "triangle_limit_exceeded": sum(
                r.get("status") == "processed_limit_exceeded" for r in records
            ),
            "skipped_demo_scene": sum(r.get("skipped_demo_scene", False) for r in records),
            "failed": sum(r.get("status") == "failed" for r in records),
            "source_bytes": sum(r.get("original_size_bytes", 0) for r in records),
            "output_bytes": sum(r.get("target_size_bytes", 0) for r in records),
        },
    }
    write_text(
        aggregate_report_path, json.dumps(report, ensure_ascii=False, indent=2)
    )

    failed = report["summary"]["failed"]
    if failed:
        raise RuntimeError(
            f"Blender processing failed for {failed} of {len(records)} models. "
            f"See {aggregate_report_path}"
        )
    return report, output


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Run stage 5 high-detail Blender optimization.")
    parser.add_argument("--source", required=True, help="Stage 3 package directory")
    parser.add_argument("--root", help="Pipeline root directory")
    parser.add_argument("--blender-path", help="Override Blender executable path")
    parser.add_argument("--limit", type=int, help="Process only the N largest FBX files")
    parser.add_argument(
        "--skip-existing", action="store_true",
        help="Resume from the aggregate report when outputs and input sizes still match.",
    )
    args = parser.parse_args()
    report, output = process_package(
        args.source,
        root=args.root,
        blender_path=args.blender_path,
        limit=args.limit,
        skip_existing=args.skip_existing,
    )
    print(json.dumps({"output": str(output), "summary": report["summary"]}, indent=2))


if __name__ == "__main__":
    main()
