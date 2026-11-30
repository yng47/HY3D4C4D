import base64, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

API = "http://127.0.0.1:8081"

def write_status(path, status, message=""):
    Path(path).write_text(json.dumps({"status": status, "message": message}), encoding="utf-8")

def request_json(url, data=None, timeout=60):
    body = None if data is None else json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def wait_for_server(status_path, timeout=180):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            request_json(API + "/health", timeout=2)
            return
        except Exception:
            write_status(status_path, "starting", "Starting Hunyuan3D server")
            time.sleep(2)
    raise TimeoutError("Hunyuan3D server did not become ready within 3 minutes")

def main():
    if len(sys.argv) != 5:
        raise RuntimeError("Usage: backend.py image_path output_obj status_json quality")
    image_path, output_obj, status_path = map(Path, sys.argv[1:4])
    quality = sys.argv[4].strip().lower()
    quality_presets = {
        "low": {"octree_resolution": 128, "num_inference_steps": 5, "guidance_scale": 5.0, "face_count": 15000},
        "medium": {"octree_resolution": 256, "num_inference_steps": 5, "guidance_scale": 5.0, "face_count": 40000},
        "high": {"octree_resolution": 512, "num_inference_steps": 15, "guidance_scale": 10.0, "face_count": 100000},
    }
    if quality not in quality_presets:
        raise ValueError("Unknown mesh quality: " + quality)
    output_obj.parent.mkdir(parents=True, exist_ok=True)
    write_status(status_path, "starting", "Preparing image")
    wait_for_server(status_path)
    image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    payload = {
        "image": image_b64,
        "remove_background": True,
        "texture": False,
        "seed": 1234,
        "octree_resolution": quality_presets[quality]["octree_resolution"],
        "num_inference_steps": quality_presets[quality]["num_inference_steps"],
        "guidance_scale": quality_presets[quality]["guidance_scale"],
        "num_chunks": 8000,
        "face_count": quality_presets[quality]["face_count"],
    }
    task = request_json(API + "/send", payload)
    uid = task["uid"]
    write_status(status_path, "processing", "Hunyuan3D is generating geometry")
    deadline = time.time() + 3600
    while time.time() < deadline:
        result = request_json(API + "/status/" + uid)
        state = result.get("status", "unknown")
        if state == "completed":
            glb_path = output_obj.with_suffix(".glb")
            glb_path.write_bytes(base64.b64decode(result["model_base64"]))
            write_status(status_path, "converting", "Converting GLB to OBJ")
            converter = Path(__file__).with_name("glb_to_obj.py")
            subprocess.run([sys.executable, str(converter), str(glb_path), str(output_obj)], check=True)
            write_status(status_path, "completed", str(output_obj))
            return
        if state == "error":
            raise RuntimeError(result.get("message", "Hunyuan generation failed"))
        write_status(status_path, state, "Hunyuan3D: " + state)
        time.sleep(3)
    raise TimeoutError("Generation timed out after 60 minutes")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        status = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("hunyuan_status.json")
        try:
            write_status(status, "error", str(exc))
        except Exception:
            pass
        raise
