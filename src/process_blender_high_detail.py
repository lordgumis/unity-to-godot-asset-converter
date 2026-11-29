import argparse
import json

from config import MAX_TRIS_ARCHITECTURE, MAX_TRIS_PROPS
from process_blender import process_package as process_package_with_blender


def process_package(source, root=None, blender_path=None, limit=None, skip_existing=False):
    return process_package_with_blender(
        source,
        root=root,
        blender_path=blender_path,
        limit=limit,
        skip_existing=skip_existing,
        output_dir_key="DIR_HIGH_DETAIL",
        max_tris_architecture=MAX_TRIS_ARCHITECTURE * 3,
        max_tris_props=MAX_TRIS_PROPS * 3,
        profile="high_detail_3x",
    )


def main():
    parser = argparse.ArgumentParser(
        description="Create a higher-detail stage-5 package from stage-3 FBX files."
    )
    parser.add_argument("--source", required=True, help="Stage-3 package directory")
    parser.add_argument("--root", help="Pipeline root directory")
    parser.add_argument("--blender-path", help="Override Blender executable path")
    parser.add_argument("--limit", type=int, help="Process only the N largest FBX files")
    parser.add_argument("--skip-existing", action="store_true", help="Resume from the stage-5 report")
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
