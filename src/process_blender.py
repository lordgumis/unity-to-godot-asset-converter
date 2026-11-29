import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from config import (
    DEMO_SCENE_TRIS_THRESHOLD,
    MAX_TRIS_ARCHITECTURE,
    MAX_TRIS_PROPS,
    configure,
    find_blender,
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


def process_package(
    source,
    root=None,
    blender_path=None,
    limit=None,
    skip_existing=False,
    output_dir_key="DIR_POST_BLENDER",
    max_tris_architecture=MAX_TRIS_ARCHITECTURE,
    max_tris_props=MAX_TRIS_PROPS,
    profile="mobile",
):
    source = Path(source).resolve()
    config = configure(root)
    ready_root = config["DIR_READY"].resolve()
    try:
        source.relative_to(ready_root)
    except ValueError as exc:
        raise ValueError(
            f"Stage 4 accepts inputs only from the stage-3 directory: {ready_root}"
        ) from exc
    if not source.is_dir() or not (source / "models").is_dir():
        raise FileNotFoundError(f"Stage 3 package with a models folder was not found: {source}")

    if blender_path and not Path(blender_path).is_file():
        raise FileNotFoundError(f"Blender executable does not exist: {blender_path}")
    blender = find_blender(blender_path) if blender_path else config["BLENDER_EXE"]
    if not blender:
        raise FileNotFoundError(
            "Blender was not found. Install Blender 5.3, set BLENDER_EXE, "
            "or pass --blender-path."
        )

    output = config[output_dir_key] / source.name
    models_out = output / "models"
    textures_out = output / "textures"
    aggregate_report_path = output / "blender_optimization_report.json"
    models_out.mkdir(parents=True, exist_ok=True)
    textures_out.mkdir(parents=True, exist_ok=True)

    source_textures = source / "textures"
    if source_textures.exists():
        for texture in source_textures.rglob("*.png"):
            relative = texture.relative_to(source_textures)
            destination = textures_out / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(texture, destination)

    for preview in source.glob("preview_sheet*.png"):
        shutil.copy2(preview, output / preview.name)

    models = sorted(
        (p for p in (source / "models").rglob("*.fbx") if p.is_file()),
        key=lambda p: (-p.stat().st_size, p.name.lower()),
    )
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be a positive integer.")
        models = models[:limit]

    current_blender_version = blender_version(blender) if models else None
    records_by_name = {}
    if skip_existing and aggregate_report_path.is_file():
        previous = json.loads(aggregate_report_path.read_text(encoding="utf-8"))
        if (
            previous.get("source_directory") == str(source)
            and previous.get("blender_version") == current_blender_version
        ):
            for record in previous.get("processed_models", []):
                name = record.get("source_file")
                model = next((p for p in models if p.name == name), None)
                if model is None or model.stat().st_size != record.get("original_size_bytes"):
                    continue
                status = record.get("status")
                output_model = models_out / f"{model.stem}.glb"
                if status in {"processed", "processed_limit_exceeded"} and not output_model.is_file():
                    continue
                if status not in {
                    "processed", "processed_limit_exceeded", "skipped_demo_scene"
                }:
                    continue
                records_by_name[name] = record

    worker = Path(__file__).with_name("blender_worker.py")
    pending = [model for model in models if model.name not in records_by_name]
    for index, model in enumerate(pending):
        output_model = models_out / f"{model.stem}.glb"
        with tempfile.TemporaryDirectory(prefix="unity_to_godot_blender_") as temp_dir:
            report_path = Path(temp_dir) / "worker-report.json"
            command = [
                str(blender), "--background", "--factory-startup",
                "--python", str(worker), "--",
                str(model), str(output_model), str(report_path),
                str(max_tris_architecture), str(max_tris_props),
                str(DEMO_SCENE_TRIS_THRESHOLD),
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if not report_path.is_file():
                record = {
                    "source_file": model.name,
                    "output_file": output_model.name,
                    "original_triangles": None,
                    "target_triangles": None,
                    "original_size_bytes": model.stat().st_size,
                    "target_size_bytes": output_model.stat().st_size if output_model.exists() else 0,
                    "skipped_demo_scene": False,
                    "status": "failed",
                    "error": result.stderr[-4000:] or result.stdout[-4000:] or
                             f"Blender exited with status {result.returncode} without writing a report.",
                }
            else:
                record = json.loads(report_path.read_text(encoding="utf-8"))
                if result.returncode != 0 and record.get("status") != "failed":
                    record["status"] = "failed"
                    record["error"] = result.stderr[-4000:]
        if record.get("status") not in {"processed", "processed_limit_exceeded"} and output_model.exists():
            output_model.unlink()
        records_by_name[model.name] = record
        print(f"[{index + 1}/{len(pending)}] {model.name}: {record['status']}")

    records = [records_by_name[model.name] for model in models]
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
    aggregate_report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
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

    parser = argparse.ArgumentParser(description="Run stage 4 Blender geometry optimization.")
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
