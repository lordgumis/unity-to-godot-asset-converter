import json
import re
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

# Blender does not reliably add the script directory to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import is_demo_scene_name


def arguments_after_separator():
    if "--" not in sys.argv:
        raise RuntimeError("Expected worker arguments after '--'.")
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 6:
        raise RuntimeError(
            "Expected source FBX, output GLB, report path, architecture limit, prop limit "
            "and demo-scene triangle threshold."
        )
    return (
        Path(args[0]), Path(args[1]), Path(args[2]),
        int(args[3]), int(args[4]), int(args[5]),
    )


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.cameras, bpy.data.lights):
        for datablock in list(datablocks):
            if datablock.users == 0:
                datablocks.remove(datablock)


def is_auxiliary(obj):
    return re.match(r"(?i)^(UCX|UBX|USP|UCP)_", obj.name) is not None


def lod_number(name):
    match = re.search(r"(?i)_LOD[_-]?(\d+)(?:\D|$)", name)
    return int(match.group(1)) if match else None


def remove_auxiliary_and_lods():
    objects = list(bpy.context.scene.objects)
    for obj in objects:
        if obj.type in {"CAMERA", "LIGHT"} or is_auxiliary(obj):
            bpy.data.objects.remove(obj, do_unlink=True)

    mesh_objects = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    lods = [lod_number(obj.name) for obj in mesh_objects]
    available = {lod for lod in lods if lod is not None}
    keep_lod = 1 if 1 in available else 0 if 0 in available else min(available, default=None)
    if keep_lod is not None:
        for obj in mesh_objects:
            rank = lod_number(obj.name)
            if rank is not None and rank != keep_lod:
                bpy.data.objects.remove(obj, do_unlink=True)

    changed = True
    while changed:
        changed = False
        for obj in list(bpy.context.scene.objects):
            if obj.type == "EMPTY" and not obj.children:
                bpy.data.objects.remove(obj, do_unlink=True)
                changed = True


def triangle_count(objects=None):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    meshes = objects if objects is not None else bpy.context.scene.objects
    count = 0
    for obj in meshes:
        if obj.type != "MESH":
            continue
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            count += sum(max(0, len(poly.vertices) - 2) for poly in mesh.polygons)
        finally:
            evaluated.to_mesh_clear()
    return count


def dimensions(objects):
    points = []
    for obj in objects:
        if obj.type == "MESH":
            points.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
    if not points:
        return (0.0, 0.0, 0.0)
    minimum = Vector((min(p[i] for p in points) for i in range(3)))
    maximum = Vector((max(p[i] for p in points) for i in range(3)))
    return tuple(maximum - minimum)


def category_limit(source, architecture_limit, prop_limit):
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(source))
    tokens = set(re.findall(r"[a-z]+|[0-9]+", normalized.lower()))
    architecture_tokens = {
        "building", "buildings", "wall", "walls", "roof", "castle", "house",
        "temple", "floor", "ground", "terrain", "landscape", "architecture",
    }
    return architecture_limit if tokens & architecture_tokens else prop_limit


def is_demo_scene(source):
    named_demo = is_demo_scene_name(source)
    return named_demo, "filename" if named_demo else None


def apply_static_scale(mesh_objects, size):
    if size <= 50:
        return False
    for obj in mesh_objects:
        obj.scale = tuple(component * 0.01 for component in obj.scale)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in mesh_objects:
        obj.select_set(True)
    if mesh_objects:
        bpy.context.view_layer.objects.active = mesh_objects[0]
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        bpy.ops.object.select_all(action="DESELECT")
        return True
    return False


def decimate(mesh_objects, target):
    current = triangle_count(mesh_objects)
    history = []
    if current <= target or current == 0 or not mesh_objects:
        return current, history
    for iteration in range(6):
        before = current
        ratio = max(0.001, min(1.0, target / current))
        bpy.ops.object.select_all(action="DESELECT")
        for obj in mesh_objects:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = mesh_objects[0]
        for obj in mesh_objects:
            modifier = obj.modifiers.new(
                name=f"Mobile_Decimate_{iteration + 1}", type="DECIMATE"
            )
            modifier.decimate_type = "COLLAPSE"
            modifier.ratio = ratio
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.modifier_apply(modifier=modifier.name)
        bpy.ops.object.select_all(action="DESELECT")
        updated = triangle_count(mesh_objects)
        history.append({
            "pass": iteration + 1,
            "input_triangles": before,
            "ratio": ratio,
            "output_triangles": updated,
        })
        if updated >= current:
            break
        current = updated
        if current <= target:
            break
    return current, history


def join_static_meshes(mesh_objects):
    if len(mesh_objects) < 2:
        return mesh_objects
    bpy.ops.object.select_all(action="DESELECT")
    for obj in mesh_objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = mesh_objects[0]
    bpy.ops.object.join()
    bpy.ops.object.select_all(action="DESELECT")
    return [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]


def write_report(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def process(source, output, report_path, architecture_limit, prop_limit, demo_threshold):
    base = {
        "source_file": source.name,
        "output_file": output.name,
        "original_triangles": 0,
        "target_triangles": 0,
        "original_size_bytes": source.stat().st_size,
        "target_size_bytes": 0,
        "skipped_demo_scene": False,
        "skip_reason": None,
        "decimate_applied": False,
        "decimation_passes": [],
        "mesh_objects_joined": False,
        "rigged_or_animated": False,
        "scale_normalized": False,
        "status": "failed",
    }
    try:
        clear_scene()
        bpy.ops.import_scene.fbx(filepath=str(source), use_anim=True)
        remove_auxiliary_and_lods()
        mesh_objects = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
        original_triangles = triangle_count(mesh_objects)
        base["original_triangles"] = original_triangles
        base["target_triangles"] = original_triangles
        base["demo_scene_triangles_threshold"] = demo_threshold
        base["exceeds_demo_scene_threshold"] = original_triangles > demo_threshold

        skipped, reason = is_demo_scene(source)
        if skipped:
            base["skipped_demo_scene"] = True
            base["skip_reason"] = reason
            base["status"] = "skipped_demo_scene"
            return base

        rigged = any(obj.type == "ARMATURE" for obj in bpy.context.scene.objects)
        base["rigged_or_animated"] = rigged
        size = max(dimensions(mesh_objects), default=0.0)
        if not rigged:
            target = category_limit(source, architecture_limit, prop_limit)
            base["target_triangle_limit"] = target
            if target == prop_limit:
                base["scale_normalized"] = apply_static_scale(mesh_objects, size)
            if original_triangles > target:
                mesh_objects = join_static_meshes(mesh_objects)
                base["mesh_objects_joined"] = len(mesh_objects) == 1
                base["target_triangles"], base["decimation_passes"] = decimate(
                    mesh_objects, target
                )
                base["decimate_applied"] = True
        elif mesh_objects:
            base["target_triangle_limit"] = category_limit(
                source, architecture_limit, prop_limit
            )
        base["triangle_limit_met"] = (
            base["target_triangles"] <= base.get("target_triangle_limit", original_triangles)
        )

        output.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.object.select_all(action="SELECT")
        result = bpy.ops.export_scene.gltf(
            filepath=str(output),
            export_format="GLB",
            export_image_format="NONE",
            export_materials="EXPORT",
            export_apply=True,
            use_selection=True,
        )
        if "FINISHED" not in result or not output.is_file():
            raise RuntimeError(f"Blender glTF export did not create {output}")
        base["target_size_bytes"] = output.stat().st_size
        base["status"] = (
            "processed" if base["triangle_limit_met"] else "processed_limit_exceeded"
        )
        return base
    except Exception as exc:
        base["error"] = str(exc)
        base["traceback"] = traceback.format_exc()
        return base
    finally:
        write_report(report_path, base)


def main():
    source, output, report, architecture_limit, prop_limit, demo_threshold = arguments_after_separator()
    result = process(source, output, report, architecture_limit, prop_limit, demo_threshold)
    if result["status"] == "failed":
        print(result.get("traceback", result.get("error", "Blender processing failed")))
        sys.exit(1)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
