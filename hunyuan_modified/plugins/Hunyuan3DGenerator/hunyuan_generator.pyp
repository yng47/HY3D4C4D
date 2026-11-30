
import c4d
from c4d import plugins, gui
import os
import json
import subprocess
import uuid
import urllib.request
import threading
import re
import time

PLUGIN_ID = 10698731

HUNYUAN_DIR = os.path.join(os.environ["PROGRAMDATA"], "Hunyuan3DGenerator", "backend")
INSTALL_DIR = os.path.dirname(HUNYUAN_DIR)

PLUGIN_ICON = c4d.bitmaps.BaseBitmap()
_icon_path = os.path.join(INSTALL_DIR, "hunyuan_generator.tif")
_res, _mov = PLUGIN_ICON.InitWith(_icon_path)
if _res != c4d.IMAGERESULT_OK:
    PLUGIN_ICON = None
MODEL_DIR = os.path.join(INSTALL_DIR, "models")
os.environ["HY3DGEN_MODELS"] = MODEL_DIR
os.environ["U2NET_HOME"] = os.path.join(MODEL_DIR, "u2net")
os.environ["HF_HOME"] = os.path.join(MODEL_DIR, "huggingface")
# Setup exe installs an embedded Python (python\python.exe); a manual install
# uses a venv (python\Scripts\python.exe). Use whichever exists.
_PYTHON_CANDIDATES = (
    os.path.join(INSTALL_DIR, "python", "python.exe"),
    os.path.join(INSTALL_DIR, "python", "Scripts", "python.exe"),
)
PYTHON_EXE = next((c for c in _PYTHON_CANDIDATES if os.path.exists(c)), _PYTHON_CANDIDATES[0])
BACKEND = os.path.join(HUNYUAN_DIR, "c4d_hunyuan_backend.py")
SERVER = os.path.join(HUNYUAN_DIR, "api_server_geometry.py")
SERVER_URL = "http://127.0.0.1:8081/health"

# Normal operation captures server output in memory; no console or log files.
# Set True only when troubleshooting and a visible console is desired.
DEBUG_SHOW_CONSOLE = False


def launch(args, name, capture_output=False):
    """Start a private Python process without creating log files."""
    full_args = [PYTHON_EXE, "-u"] + args
    if DEBUG_SHOW_CONSOLE:
        return subprocess.Popen(
            ["cmd.exe", "/k"] + full_args,
            cwd=HUNYUAN_DIR,
            creationflags=subprocess.CREATE_NEW_CONSOLE
        )

    return subprocess.Popen(
        full_args,
        cwd=HUNYUAN_DIR,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture_output else subprocess.DEVNULL,
        stderr=subprocess.STDOUT if capture_output else subprocess.DEVNULL,
        bufsize=0,
        creationflags=subprocess.CREATE_NO_WINDOW
    )


_ACTIVE_DIALOG = None


def format_elapsed(seconds):
    """Seconds -> 'MM:SS:mmm' (minutes, seconds, milliseconds)."""
    total_ms = int(round(seconds * 1000))
    minutes, rest = divmod(total_ms, 60000)
    secs, ms = divmod(rest, 1000)
    return "%02d:%02d:%03d" % (minutes, secs, ms)


def _get_process_command_line(pid):
    """Return a process command line through Windows CIM, if readable."""
    command = (
        "$p = Get-CimInstance Win32_Process -Filter 'ProcessId = "
        + str(int(pid))
        + "'; if ($p) { $p.CommandLine }"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-Command", command],
        capture_output=True, text=True, timeout=8,
        creationflags=subprocess.CREATE_NO_WINDOW
    )
    return (result.stdout or "").strip().lower()


def _kill_process_tree(process):
    """Force-terminate a process and its children, if still alive."""
    if process is None:
        return False
    try:
        if process.poll() is not None:
            return False
    except Exception:
        pass

    pid = getattr(process, "pid", None)
    if not pid:
        return False

    result = subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        capture_output=True, text=True, timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW
    )
    if result.returncode != 0:
        # It may have exited between poll() and taskkill.
        try:
            return process.poll() is not None
        except Exception:
            return False
    return True


def force_stop_hunyuan(processes=(), only_ours=False):
    """Kill the given processes plus orphaned Hunyuan3D server/backend processes.

    Returns (stopped_any, errors). Touches no Cinema 4D UI, so it is safe to call
    from a background thread or while a window is closing.
    only_ours=True limits the orphan sweep to processes running from this
    installation (INSTALL_DIR), so a separate development copy is left alone.
    """
    stopped_any = False
    errors = []

    for proc in processes:
        try:
            if _kill_process_tree(proc):
                stopped_any = True
        except Exception as exc:
            errors.append("Plugin process: " + str(exc))

    install_marker = INSTALL_DIR.lower()
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True, text=True, timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        listener_pids = set()
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP":
                local_address = parts[1]
                state = parts[3].upper()
                pid = parts[4]
                if (local_address.endswith(":8081")
                        and state == "LISTENING"
                        and pid.isdigit()):
                    listener_pids.add(pid)

        process_query = (
            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine "
            "-and ($_.CommandLine -like '*c4d_hunyuan_backend.py*' "
            "-or $_.CommandLine -like '*api_server_geometry.py*') } "
            "| Select-Object -ExpandProperty ProcessId"
        )
        process_result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-Command", process_query],
            capture_output=True, text=True, timeout=12,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        candidate_pids = set(listener_pids)
        for value in (process_result.stdout or "").splitlines():
            value = value.strip()
            if value.isdigit():
                candidate_pids.add(value)

        for pid in candidate_pids:
            try:
                command_line = _get_process_command_line(pid)
                if only_ours and install_marker not in command_line:
                    continue
                is_server = "api_server_geometry.py" in command_line
                is_backend = "c4d_hunyuan_backend.py" in command_line

                if not (is_server or is_backend):
                    if pid in listener_pids:
                        errors.append(
                            "Port 8081 is used by a process that does not "
                            "identify as Hunyuan3D (PID " + pid
                            + "); it was left running."
                        )
                    continue

                kill_result = subprocess.run(
                    ["taskkill", "/PID", pid, "/T", "/F"],
                    capture_output=True, text=True, timeout=12,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                if kill_result.returncode == 0:
                    stopped_any = True
                else:
                    details = (kill_result.stderr or kill_result.stdout or "").strip()
                    errors.append("Hunyuan3D PID " + pid + ": " + (details or "taskkill failed"))
            except Exception as exc:
                errors.append("Hunyuan3D PID " + pid + ": " + str(exc))
    except Exception as exc:
        errors.append("Could not inspect port 8081: " + str(exc))

    return stopped_any, errors


class HunyuanDialog(gui.GeDialog):

    def __init__(self):
        super().__init__()
        self.image_path = ""
        self.status_path = ""
        self.obj_path = ""
        self.process = None
        self.server_process = None
        self.progress_step = 0
        self.progress_active = False
        self.generation_started = None

        # Server console output is consumed off the UI thread and kept in memory.
        self._server_output_thread = None
        self._server_output_lock = threading.Lock()
        self._server_output_message = ""
        self._server_output_percent = 0
        self._server_output_seen = False

        # Server health checks run in the background. The Cinema 4D UI thread
        # only reads this cached value and never waits for an HTTP response.
        self._server_status_lock = threading.Lock()
        self._server_running = False
        self._server_checker = None
        self._server_checker_stop = threading.Event()

    def SetProgressBar(self, percent=None):
        """Display a determinate bar, or an animated activity marker."""
        width = 24
        if percent is None:
            marker_width = 5
            position = self.progress_step % (width - marker_width + 1)
            bar = (
                " " * position
                + "￭" * marker_width
                + " " * (width - position - marker_width)
            )
            self.progress_step += 1
            label = "Working"
        else:
            filled = max(0, min(width, int(width * percent / 100)))
            bar = "￭" * filled + "-" * (width - filled)
            label = str(int(percent)) + "%"

        self.SetString(1006, "[" + bar + "] " + label)

    def _InterpretServerLine(self, line):
        """Show a concise startup label, then real percentages from progress bars."""
        clean = " ".join(str(line).strip().split())
        if not clean:
            return

        lower = clean.lower()

        # Ignore routine HTTP access/health-check traffic entirely.
        request_markers = (
            '"get /health', '"get /status/', '"post /send',
            '"get /docs', '"get /openapi.json'
        )
        if any(marker in lower for marker in request_markers):
            return
        if "http/1.1" in lower and any(
            marker in lower for marker in ('"get ', '"post ', '"put ', '"delete ', '"options ')
        ):
            return

        # TQDM-style output typically contains a percentage and a pipe-delimited
        # bar, often followed by completed/total and an iteration rate.
        percentages = re.findall(r"(?<!\d)(\d{1,3})%", clean)
        is_progress_line = (
            bool(percentages)
            and "|" in clean
            and (
                "/" in clean
                or "it/s" in lower
                or "s/it" in lower
                or "volume decoding" in lower
            )
        )

        with self._server_output_lock:
            self._server_output_seen = True

            if is_progress_line:
                # Keep the original stage name, but discard the verbose tqdm
                # counters, timing, throughput and bar after the percentage.
                stage = clean.split("%", 1)[0]
                stage = re.sub(r"\s*:?\s*\d{1,3}$", "", stage).strip()
                stage = re.sub(r"^.*?stdout\s*\|\s*", "", stage, flags=re.IGNORECASE)
                stage = stage.strip(" |:-") or "Processing"

                # Reserve the final 5% for conversion and successful C4D import.
                percent = min(95, max(0, int(percentages[-1])))
                self._server_output_percent = max(
                    self._server_output_percent, percent
                )
                self._server_output_message = stage
            elif self._server_output_percent == 0:
                # Hide startup chatter (including MOE/model-loading messages).
                # Keep the UI stable until the first actual progress bar appears.
                self._server_output_message = "Starting server"

    def _ReadServerOutput(self, process):
        """Read stdout/stderr continuously without ever blocking Cinema 4D."""
        stream = process.stdout
        if stream is None:
            return
        pending = ""
        try:
            while True:
                chunk = stream.read(1)
                if not chunk:
                    break
                if isinstance(chunk, bytes):
                    chunk = chunk.decode("utf-8", "replace")
                if chunk in ("\n", "\r"):
                    if pending.strip():
                        self._InterpretServerLine(pending)
                    pending = ""
                else:
                    pending += chunk
                    # Avoid unbounded buffering if a library emits a very long line.
                    if len(pending) > 8192:
                        self._InterpretServerLine(pending[-8192:])
                        pending = ""
            if pending.strip():
                self._InterpretServerLine(pending)
        except Exception as exc:
            self._InterpretServerLine("Server output reader: " + str(exc))
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _StartServerOutputReader(self):
        if self.server_process is None or self.server_process.stdout is None:
            return
        self._server_output_thread = threading.Thread(
            target=self._ReadServerOutput,
            args=(self.server_process,),
            name="Hunyuan3DConsoleReader",
            daemon=True
        )
        self._server_output_thread.start()

    def _GetServerProgress(self):
        with self._server_output_lock:
            return (
                self._server_output_seen,
                self._server_output_message,
                self._server_output_percent
            )

    def IsServerRunning(self):
        try:
            with urllib.request.urlopen(SERVER_URL, timeout=0.7) as response:
                return response.status == 200
        except Exception:
            return False

    def _ServerStatusWorker(self):
        """Poll the local server without blocking Cinema 4D's UI thread."""
        while not self._server_checker_stop.is_set():
            running = self.IsServerRunning()
            with self._server_status_lock:
                self._server_running = running
            # Check every 3 seconds. The wait is interruptible and this thread
            # never calls Cinema 4D UI methods.
            self._server_checker_stop.wait(3.0)

    def UpdateServerStatus(self):
        """Update UI from cached status; performs no network or file I/O."""
        with self._server_status_lock:
            running = self._server_running
        self.SetString(1007, "Server: " + ("ON" if running else "OFF"))
        # Force Stop is intentionally always available, even when the
        # health check reports OFF or cannot reach the server.
        self.Enable(1008, True)
        return running

    def StopServer(self):
        """Force-stop an active generation and any Hunyuan server on port 8081."""
        processes = [self.process, self.server_process]
        self.process = None
        self.server_process = None
        stopped_any, errors = force_stop_hunyuan(processes)

        # Reset the generation UI/state so a stopped job cannot keep updating
        # the progress bar or import a partially generated file.
        self.progress_active = False
        self.progress_step = 0
        self.status_path = ""
        self.generation_started = None
        with self._server_output_lock:
            self._server_output_message = ""
            self._server_output_percent = 0
            self._server_output_seen = False
        with self._server_status_lock:
            self._server_running = False

        self.SetProgressBar(0)
        self.SetString(1007, "Server: OFF")
        if stopped_any:
            self.SetString(1005, "Status: Hunyuan3D server stopped")
        elif not errors:
            self.SetString(1005, "Status: No Hunyuan3D process found")
        else:
            self.SetString(1005, "Status: Stop attempted; check message")

        if errors:
            gui.MessageDialog(
                "Force Stop completed with notes:\n\n" + "\n".join(errors)
            )

    def DestroyWindow(self):
        """Window closed: stop the health-check thread and force-stop the server.

        No UI calls here. The kill runs in a background thread so closing the
        window never freezes Cinema 4D (taskkill/PowerShell can take seconds).
        """
        self._server_checker_stop.set()
        processes = [self.process, self.server_process]
        self.process = None
        self.server_process = None
        self.status_path = ""
        self.progress_active = False
        self.generation_started = None
        threading.Thread(
            target=force_stop_hunyuan,
            args=(processes, True),
            name="Hunyuan3DShutdown",
            daemon=True
        ).start()

    def CreateLayout(self):
        self.SetTitle("Hunyuan3D Generator")

        self.AddStaticText(
            1001, c4d.BFH_LEFT,
            name="Reference image"
        )

        self.AddButton(
            1002, c4d.BFH_LEFT,
            name="Select Image"
        )

        self.AddStaticText(
            1003, c4d.BFH_SCALEFIT,
            name="No image selected"
        )

        self.AddStaticText(
            1009, c4d.BFH_LEFT,
            name="Mesh quality"
        )
        self.AddComboBox(1010, c4d.BFH_LEFT, 150)
        self.AddChild(1010, 0, "Low")
        self.AddChild(1010, 1, "Medium")
        self.AddChild(1010, 2, "High")
        self.SetInt32(1010, 1)

        self.AddSeparatorH(c4d.BFH_SCALEFIT)

        self.AddButton(
            1004, c4d.BFH_SCALEFIT,
            name="Generate 3D Model"
        )

        self.AddStaticText(
            1007, c4d.BFH_LEFT,
            name="Server: OFF"
        )

        self.AddButton(
            1008, c4d.BFH_LEFT,
            name="Force Stop Server"
        )
        self.Enable(1008, True)

        self.AddStaticText(
            1005, c4d.BFH_SCALEFIT,
            name="Status: Idle"
        )

        self.AddStaticText(
            1006, c4d.BFH_SCALEFIT,
            name="[------------------------] 0%"
        )

        return True

    def InitValues(self):
        self.SetString(1007, "Server: checking...")
        self.Enable(1008, True)

        # Start one daemon worker for this dialog. It checks server health in
        # the background; Timer() only displays the most recently cached state.
        if self._server_checker is None or not self._server_checker.is_alive():
            self._server_checker_stop.clear()
            self._server_checker = threading.Thread(
                target=self._ServerStatusWorker,
                name="Hunyuan3DServerHealthCheck",
                daemon=True
            )
            self._server_checker.start()

        self.SetTimer(1500)
        return True

    def Timer(self, msg):
        self.UpdateServerStatus()

        if not self.status_path:
            return

        if not os.path.exists(self.status_path):
            if self.progress_active:
                self.SetProgressBar()
            return

        try:
            with open(
                self.status_path, "r", encoding="utf-8"
            ) as f:
                data = json.load(f)

            state = data.get("status", "unknown")
            message = data.get("message", state)
            server_seen, server_message, server_percent = self._GetServerProgress()

            if state in ("starting", "processing") and server_seen:
                message = server_message
                self.SetString(1005, "Status: " + str(message))
                self.progress_active = True
                if server_percent > 0:
                    self.SetProgressBar(server_percent)
                else:
                    self.SetProgressBar()
            else:
                self.SetString(1005, "Status: " + str(message))

            if state in ("starting", "processing") and not server_seen:
                self.progress_active = True
                self.SetProgressBar()
            elif state == "converting":
                self.progress_active = False
                self.SetString(1005, "Status: Converting model")
                self.SetProgressBar(max(97, server_percent))
            elif state == "completed":
                # Backend completion means OBJ conversion is done, not that
                # Cinema 4D has imported the model yet. Reserve 100% for import.
                self.progress_active = False
                self.SetString(1005, "Status: Importing model")
                self.SetProgressBar(99)

            if state == "completed":
                if os.path.exists(self.obj_path):
                    doc = c4d.documents.GetActiveDocument()

                    result = c4d.documents.MergeDocument(
                        doc,
                        self.obj_path,
                        c4d.SCENEFILTER_OBJECTS
                    )

                    if result:
                        c4d.EventAdd()
                        took = ""
                        if self.generation_started is not None:
                            took = " - " + format_elapsed(
                                time.perf_counter() - self.generation_started
                            )
                            self.generation_started = None
                        self.SetString(
                            1005,
                            "Status: Model imported successfully" + took
                        )
                        self.SetProgressBar(100)
                    else:
                        self.SetString(
                            1005,
                            "Status: OBJ import failed"
                        )
                        self.SetProgressBar(0)

                self.status_path = ""

            elif state == "error":
                self.progress_active = False
                self.SetProgressBar(0)
                gui.MessageDialog(
                    "Hunyuan3D error:\n" + str(message)
                )
                self.status_path = ""

        except Exception as e:
            self.SetString(
                1005, "Status error: " + str(e)
            )

    def Command(self, cid, msg):

        if cid == 1002:
            path = c4d.storage.LoadDialog(
                title="Select reference image",
                flags=c4d.FILESELECT_LOAD
            )

            if path:
                self.image_path = path
                self.SetString(1003, path)

            return True

        if cid == 1008:
            self.StopServer()
            return True

        if cid == 1004:

            if not self.image_path:
                gui.MessageDialog(
                    "Please select an image first."
                )
                return True

            if self.process is not None:
                if self.process.poll() is None:
                    gui.MessageDialog(
                        "Generation is already running."
                    )
                    return True

            if not os.path.exists(BACKEND):
                gui.MessageDialog(
                    "Backend script not found:\n" + BACKEND
                )
                return True

            if not os.path.exists(PYTHON_EXE):
                gui.MessageDialog(
                    "Hunyuan Python not found:\n" + PYTHON_EXE
                )
                return True

            token = str(uuid.uuid4())

            filename = os.path.splitext(
                os.path.basename(self.image_path)
            )[0]

            self.obj_path = os.path.join(
                os.path.dirname(self.image_path),
                filename + "_hunyuan.obj"
            )

            self.status_path = os.path.join(
                HUNYUAN_DIR,
                "c4d_status_" + token + ".json"
            )

            try:
                if os.path.exists(self.status_path):
                    os.remove(self.status_path)

                with self._server_output_lock:
                    self._server_output_message = ""
                    self._server_output_percent = 0
                    self._server_output_seen = False

                # Time is measured from here (server start) until the model is imported.
                self.generation_started = time.perf_counter()

                # Start the API server only if it is not already responding.
                try:
                    with urllib.request.urlopen(SERVER_URL, timeout=1):
                        server_ready = True
                except Exception:
                    server_ready = False

                if not server_ready:
                    os.makedirs(os.path.join(HUNYUAN_DIR, "hunyuan_cache"), exist_ok=True)
                    self.server_process = launch(
                        [SERVER, "--host", "127.0.0.1", "--port", "8081"],
                        "server",
                        capture_output=True
                    )
                    self._StartServerOutputReader()

                quality_index = self.GetInt32(1010)
                quality = ("low", "medium", "high")[
                    max(0, min(2, quality_index))
                ]
                self.process = launch(
                    [BACKEND, self.image_path, self.obj_path, self.status_path, quality],
                    "backend"
                )

                self.progress_active = True
                self.progress_step = 0
                self.SetString(
                    1005,
                    "Status: Starting Hunyuan3D..."
                )
                self.SetProgressBar()

                self.SetTimer(500)

            except Exception as e:
                gui.MessageDialog(
                    "Could not start backend:\n" + str(e)
                )

            return True

        return True


class HunyuanGenerator(plugins.CommandData):

    dialog = None

    def Execute(self, doc):
        global _ACTIVE_DIALOG

        if self.dialog is None:
            self.dialog = HunyuanDialog()
        _ACTIVE_DIALOG = self.dialog

        return self.dialog.Open(
            c4d.DLG_TYPE_ASYNC,
            PLUGIN_ID,
            defaultw=480,
            defaulth=220
        )


def PluginMessage(id, data):
    """Cinema 4D is quitting: make sure no Hunyuan3D process is left running."""
    if id == c4d.C4DPL_ENDACTIVITY:
        dialog = _ACTIVE_DIALOG
        processes = [dialog.process, dialog.server_process] if dialog else []
        force_stop_hunyuan(processes, only_ours=True)
        return True
    return False


if __name__ == "__main__":

    plugins.RegisterCommandPlugin(
        id=PLUGIN_ID,
        str="Hunyuan3D Generator",
        info=0,
        icon=PLUGIN_ICON,
        help="Generate geometry with local Hunyuan3D",
        dat=HunyuanGenerator()
    )




