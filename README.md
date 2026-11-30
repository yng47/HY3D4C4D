# HY3D4C4D
Hunyuan3D 2-1 for Cinema 4D (currently tested with c4d2024 only)

<img src="hunyuan_modified/preview/preview3.png">

Cinema 4D 2024 plugin that generates geometry from an image with a local
[Hunyuan3D-2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1) server.
Not affiliated with Tencent. Hunyuan3D code and models are under Tencent's license.

<p>
  <img src="hunyuan_modified/preview/preview2.png" width="320">
  <img src="hunyuan_modified/preview/preview1.png" width="320">
</p>

**Requirements:** Windows, NVIDIA GPU (about 10 GB VRAM) CUDA support,
Cinema 4D 2024, Python 3.10, about 12,6 GB free disk space.

## 1. Create the folder
Use `C:\ProgramData\Hunyuan3DGenerator\backend` (the plugin looks for it there).

## 2. Download from the official repo
From https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1 take only these and put
them in `backend\`:
- the `hy3dshape` folder (copy it whole)
- `api_models.py`
- `logger_utils.py`
- `torchvision_fix.py`
- `requirements.txt`

## 3. Download from this repo
Put these in `backend\`: `hunyuan_generator.tif`, `api_server_geometry.py`, `model_worker_geometry.py`,
`c4d_hunyuan_backend.py`, `glb_to_obj.py`, `constants.py`.
(These are icon, original files clipped to generate geometry only and plugin connection.)

## 4. Python and dependencies
Install Python 3.10, then in PowerShell:
```
cd C:\ProgramData\Hunyuan3DGenerator
py -3.10 -m venv python
python\Scripts\python.exe -m pip install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cu124
python\Scripts\python.exe -m pip install -r backend\requirements.txt
```
Texture-generation steps from the official guide (custom_rasterizer, mesh
painter, RealESRGAN) are not needed. This plugin only generates geometry.

## 5. Models
```
python\Scripts\python.exe -m pip install -U "huggingface_hub[cli]"
python\Scripts\huggingface-cli.exe download tencent/Hunyuan3D-2.1 --include "hunyuan3d-dit-v2-1/*" --local-dir models\tencent\Hunyuan3D-2.1
mkdir models\u2net
Invoke-WebRequest https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx -OutFile models\u2net\u2net.onnx
```

## 6. Plugin
Copy `plugins\Hunyuan3DGenerator` (with `hunyuan_generator.pyp`) into
`C:\Program Files\Maxon Cinema 4D 2024\plugins\`.
Restart Cinema 4D.

## Troubleshooting
To see the server output, set `DEBUG_SHOW_CONSOLE = True` in the `.pyp`.
