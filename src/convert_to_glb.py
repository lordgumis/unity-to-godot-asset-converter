import sys
from pathlib import Path

import bpy


src = Path(sys.argv[sys.argv.index("--") + 1])
dst = Path(sys.argv[sys.argv.index("--") + 2])

bpy.ops.wm.read_factory_settings(use_empty=True)
suffix = src.suffix.lower()
if suffix == ".fbx":
    bpy.ops.import_scene.fbx(filepath=str(src))
elif suffix == ".gltf":
    bpy.ops.import_scene.gltf(filepath=str(src))
elif suffix == ".obj":
    bpy.ops.wm.obj_import(filepath=str(src))
elif suffix == ".glb":
    bpy.ops.import_scene.gltf(filepath=str(src))
else:
    raise RuntimeError(f"Unsupported model format: {suffix}")

dst.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.export_scene.gltf(
    filepath=str(dst),
    export_format="GLB",
    export_image_format="NONE",
)
