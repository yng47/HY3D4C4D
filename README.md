# HY3D4C4D
Hunyuan3D 2-1 for Cinema 4D

<img src="hunyuan_modified/preview/preview3.png">

Cinema 4D plugin that generates geometry from an image with a local
[Hunyuan3D-2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1) server.
Tested with C4D2023, 2024. Expected to run on other versions as well.
Not affiliated with Tencent. Hunyuan3D code and models are under Tencent's license.

<p>
  <img src="hunyuan_modified/preview/preview2.png" width="320">
  <img src="hunyuan_modified/preview/preview1.png" width="320">
</p>

## How it works

1. **Plugin (Cinema 4D).** `hunyuan_generator.pyp` shows the window. When you
   press Generate, it checks whether the server is already running at
   `http://127.0.0.1:8081/health`.
2. **Server.** If not, the plugin starts `api_server_geometry.py` with the
   private Python. It is a FastAPI app served by Uvicorn on port 8081. The
   Hunyuan3D shape model and the U2Net background remover are loaded from the
   `models` folder, which is why the first generation takes longer.
3. **Backend script.** The plugin also starts `c4d_hunyuan_backend.py`. It
   waits for the server to be ready, then sends the image and the chosen
   quality preset (octree resolution, steps, guidance, face count) to the
   server (`/send`), and polls `/status/<id>` until the job is done.
4. **Result.** The server returns a GLB model. `glb_to_obj.py` converts it to
   an OBJ file next to your image (`<image name>_hunyuan.obj`), and the
   plugin imports it into the open Cinema 4D scene.
5. **Progress.** The backend writes its state to a small JSON status file,
   which the plugin reads on a timer. The plugin also reads the server's
   console output to show the real progress percentage. The status line
   shows the total time when the import finishes.
6. **Stopping.** Closing the plugin window, or quitting Cinema 4D, stops the
   server and backend processes. "Force Stop Server" does the same on demand.

Everything runs locally on your GPU. No images or models are sent anywhere.

**Requirements:** Windows, NVIDIA GPU (about 10 GB VRAM) CUDA support,
Cinema 4D, Python 3.10, about 12,6 GB free disk space.

## 0. Download and install automatically (optional)
Go to [Hunyuan3DGeneratorSetup.exe](https://github.com/yng47/HY3D4C4D/blob/main/Hunyuan3DGeneratorSetup.exe) and download raw. 
Simply launch the installer, there will be list of downloads provided.

## 1. Manual Install
Prepare folder `C:\ProgramData\Hunyuan3DGenerator\backend` (the plugin looks for it there).

## 2. Download from the official repo
From https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1 take only these and put
them in `backend\`:
- the `hy3dshape` folder (copy it whole)
- `api_models.py`
- `logger_utils.py`
- `torchvision_fix.py`
- `requirements.txt`

## 3. Download from this repo
Put these in `backend\`: 
`hunyuan_generator.tif`, 
`api_server_geometry.py`, 
`model_worker_geometry.py`,
`c4d_hunyuan_backend.py`, 
`glb_to_obj.py`, 
`constants.py`.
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
