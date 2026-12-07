# Unity to Godot Asset Converter

A Windows-first Python pipeline that converts and catalogs Unity Asset Store and Unreal Engine/Fab 3D packages for Godot 4.7.2, Android, and the Compatibility renderer.

The converter extracts Unity `.unitypackage` archives without a Unity Editor installation, filters unnecessary source files, converts textures to PNG, processes 3D models for Android, generates previews, and writes a detailed `manifest.json`. The normal pipeline produces high-detail GLBs for FBX models and texture-only output for packages without transferable models; temporary folders are removed only after every requested package completes successfully.

## What it does

- Extracts `.unitypackage` archives through a two-pass safe tar reader
- Keeps `.mat` material files and builds a GUID-to-path index
- Maps Unity material texture properties to exported texture files
- Converts PNG, TGA, JPEG, TIFF, PSD and 16-bit textures to PNG
- Resizes textures for architecture or prop categories
- Recognizes common albedo, normal, ORM, metallic, roughness, AO and emission maps
- Optionally flips the normal map green channel for Unreal Engine exports
- Keeps supported source models in the temporary stage-3 folder
- Imports FBX models in Blender 5.3 and writes geometry-optimized GLB files to the final stage
- Preserves Unity asset names and folder paths beneath `models/` and `textures/`
- Exports PNG textures even when a package has no FBX models
- Does not convert Unity-specific VFX Graph, particle systems or shaders
- Filters collision meshes and Unity/Unreal demo, scene and documentation files
- Creates paginated 256-pixel preview sheets
- Writes model, texture, material and disk-saving information to `manifest.json`

## Output format

Textures are always written to PNG by default. PNG is also the format required by the pipeline's output contract, even if the source was TGA, JPEG, TIFF or PSD.

Godot converts PNG textures again during import for ETC2/ASTC. This pipeline's PNG disk optimization reduces source storage and import data, but the final VRAM footprint depends on Godot-imported resolution and texture compression settings.

Example final output:

```text
D:\GAME_DEVELOPMENT\ASSETS_3D\05_Pliki_Do_Godota_Post_Blender_High_Detail\<package>\
├── models\
│   └── Assets\<original folders>\<model name>.glb
├── textures\
│   └── Assets\<original folders>\<texture name>.png
├── preview_sheet.png
├── preview_sheet_02.png
└── blender_optimization_report.json
```

The relative Unity path and original base filename are preserved in both folders; only model and texture extensions change to `.glb` and `.png`.

## Requirements

- Python 3.11 or newer
- Windows 10/11 is recommended
- 64-bit Pillow and NumPy support
- Blender 5.3 for final FBX-to-GLB processing
- Sufficient disk space for extracted and optimized assets

Python packages:

| Package | Purpose |
|---|---|
| Pillow | PNG/TGA/JPEG/TIFF/PSD image loading and resizing |
| NumPy | Image and numeric processing |
| trimesh | Reading GLB geometry and reporting triangle/bounding-box data |
| pytest | Unit tests |

## Installation

```powershell
git clone https://github.com/<owner>/unity-to-godot-asset-converter.git
cd unity-to-godot-asset-converter
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

If `python` is not available from PATH, install Python 3.12 from the Microsoft Store or use `py -3.12`.

## Blender setup

Blender 5.3 is required for stage 5 when a package contains FBX models. Texture-only packages are exported without Blender. The pipeline preserves original model formats in its temporary stage-3 folder so Blender can import the source FBX files.

The converter looks for Blender in `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`, other `C:\Program Files\Blender Foundation\` version folders, and `PATH`. Override detection using `--blender-path` or `BLENDER_EXE`.

Install Blender 5.3 from the [official Blender downloads page](https://www.blender.org/download/). No add-ons or Blender Python packages need to be installed; Blender's bundled Python runs the worker script.

```powershell
$env:BLENDER_EXE = "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
```

Or set the persistent environment variable:

```powershell
[Environment]::SetEnvironmentVariable(
    "BLENDER_EXE",
    "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe",
    "User"
)
```

## Directory layout

The default pipeline root is `D:\GAME_DEVELOPMENT\ASSETS_3D`. The numbered folders are created under it:

```text
D:\GAME_DEVELOPMENT\ASSETS_3D\01_Zrodla\
  Unity\
  Unreal_Exported\<package>\
D:\GAME_DEVELOPMENT\ASSETS_3D\02_Wypakowane_Raw\<package>\             # temporary
D:\GAME_DEVELOPMENT\ASSETS_3D\03_Gotowe_Pod_Godota\<package>\          # temporary
D:\GAME_DEVELOPMENT\ASSETS_3D\05_Pliki_Do_Godota_Post_Blender_High_Detail\<package>\
%APPDATA%\Unity\Asset Store-5.x\
```

Stages 2 and 3 are temporary working data. The runner removes package-specific folders only after every requested package has produced verified stage-5 output: GLBs within their geometry limits, or all PNG textures for a texture-only package. It also removes the numbered stage folders if they are then empty. If extraction, texture processing, Blender, or output verification fails, the intermediate folders are retained and the error is printed.

The pipeline does not create stage 4. Stage 5 is generated from the original stage-3 FBX files and uses geometry targets of 45,000 triangles for architecture and 9,000 for props. Files are skipped as demo scenes only when their names contain explicit `demo`, `example`, `showcase`, `overview`, `scene`, `map` or `collection` tokens. Skinned/armature models are exported without Decimate to protect their deformation. A limit-exceeded result blocks cleanup so the input remains available for another attempt.

The high-detail stage processes FBX models. A package with textures but no FBX models is exported as a texture-only package; Unity-specific VFX Graph, particle systems, shaders and scripts are not converted. Packages containing other 3D model formats are reported as incomplete and their temporary folders are kept rather than silently dropping those models.

Existing pipeline folders are not moved automatically. To keep using the previous layout directly under `D:\`, pass `--root "D:\"`. Override the root for testing or another location:

```powershell
python src/run_pipeline.py --root "C:\AssetPipeline" --batch-all
```

The environment variable `PIPELINE_ROOT` and the `--root` command-line argument are also supported.

## Usage

Process one Unity package:

```powershell
python src/run_pipeline.py `
  --unity-file "D:\GAME_DEVELOPMENT\ASSETS_3D\01_Zrodla\Unity\DarkHalls.unitypackage" `
  --force
```

On success, this produces the final package under `05_Pliki_Do_Godota_Post_Blender_High_Detail` and removes that package's temporary stage-2 and stage-3 folders. Source files are not changed.

Process one Unreal Engine bulk export:

```powershell
python src/run_pipeline.py `
  --ue-dir "D:\GAME_DEVELOPMENT\ASSETS_3D\01_Zrodla\Unreal_Exported\UltimateAnimalBundle"
```

Process Unity cache and manually copied Unity sources:

```powershell
python src/run_pipeline.py --batch-all
```

Run the high-detail stage on an existing stage-3 package:

```powershell
python src/run_pipeline.py --step-high-detail --package medival
```

The older `--step-blender` spelling remains an alias for `--step-high-detail`. On success, the runner also removes the matching temporary stage-2 and stage-3 folders.

Preview without processing:

```powershell
python src/run_pipeline.py --batch-all --dry-run
```

## Command-line options

| Option | Purpose |
|---|---|
| `--root PATH` | Override the pipeline root directory |
| `--unity-file PATH` | Process one `.unitypackage` |
| `--ue-dir PATH` | Process one Unreal bulk-export directory |
| `--batch-all` | Process Unity cache, Unity source folder and Unreal source folders |
| `--dry-run` | Print planned work without changing output |
| `--force` | Ignore idempotency `.done` markers |
| `--lod N` | Prefer LOD number `N`; default is `1` |
| `--keep-lod0` | Keep LOD0 in addition to the selected LOD |
| `--no-flip-normal-y` | Disable Unreal-style green-channel inversion |
| `--arch-limit N` | Max texture edge for architecture textures (default 1024) |
| `--prop-limit N` | Max texture edge for prop textures (default 512) |
| `--pot` | Round texture dimensions to powers of two |
| `--step-high-detail` | Run stage 5 after a package run, or by itself with `--package` |
| `--package NAME` | Select an existing stage-3 package for `--step-high-detail` |
| `--blender-path PATH` | Override the detected Blender executable |

`--batch-all` performs extraction and stage 3 followed by stage 5 for each discovered package. Temporary folders are cleaned only after all selected packages finish successfully.

## Texture rules

- Architecture/castle/wall/building-like textures are limited to 1024 px.
- Props, characters, weapons, rocks, grass and unknown textures are limited to 512 px.
- Resolution is never increased.
- Original texture names are retained; recognized map types are recorded in the manifest.
- 16-bit TIFF/PNG data is normalized through Pillow.
- Alpha is preserved when the source image actually contains usable alpha.
- Normal maps are detected by filename and may be flipped for Unreal Engine Y convention.

## Windows long paths

The pipeline uses a `\\?\` prefix for absolute Windows paths where appropriate. For other Windows tools, enable long paths in an elevated terminal:

```powershell
New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" `
  -Name "LongPathsEnabled" -Value 1 -PropertyType DWORD -Force
```

Restart Windows after changing this setting.

## Testing

Run the synthetic Unity-package tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests cover token classification, PBR map detection, normal-map color inversion, safe unpacking, filtering, PNG conversion and manifest/preview generation.

## Security and source isolation

The pipeline never modifies or deletes source cache/package/export files. After verified success, it deletes only the package-specific generated folders under `02_Wypakowane_Raw` and `03_Gotowe_Pod_Godota`; on failure they are retained. Archive paths are normalized and rejected if absolute or if they contain `..`; Windows-invalid characters and case conflicts are handled safely.

## License and asset rights

The project source code is MIT licensed. Downloaded asset packages remain subject to their own licenses.

Before using a package, verify its license. Unity packages and Unreal Marketplace/Fab assets may prohibit redistribution or use outside the intended engine or platform. Downloaded assets should not be committed to this converter repository.
