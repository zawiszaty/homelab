"""Install immutable per-service Compose overrides and verify each request log."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
APPS = {
    "immich-server": ("immich", "node", 2283, "/api/server/ping"),
    "jellyfin": (".", "dotnet", 8096, "/health"),
    "n8n": ("infrastructure", "node", 5678, "/healthz"),
    "jellyseerr": (".", "node", 5055, "/api/v1/status"),
    "sonarr": (".", "dotnet", 8989, "/ping"),
    "radarr": (".", "dotnet", 7878, "/ping"),
    "lidarr": (".", "dotnet", 8686, "/ping"),
    "prowlarr": (".", "dotnet", 9696, "/ping"),
    "bazarr": (".", "python", 6767, "/"),
}
FILES = {
    "node": ("request.cjs", "NODE_OPTIONS", "--require=/opt/request-log/request.cjs"),
    "dotnet": ("build/RequestLog.dll", "DOTNET_STARTUP_HOOKS", "/opt/request-log/RequestLog.dll"),
    "python": ("sitecustomize.py", "PYTHONPATH", "/opt/request-log"),
}
MARK = "x-homelab-request-logs"


def docker(folder, *args):
    return subprocess.check_output(["docker", *args], cwd=folder, timeout=180).decode().strip()


def state(folder, service):
    cid = docker(folder, "compose", "ps", "-q", service)
    if not cid:
        raise RuntimeError(f"{service} is not running")
    return json.loads(docker(folder, "inspect", cid))[0]


def verify(folder, service, port, path, logging):
    end = time.monotonic() + (420 if service == "jellyfin" else 180)
    baseline = state(folder, service)["RestartCount"]
    while time.monotonic() < end:
        time.sleep(2)
        info = state(folder, service)
        if info["RestartCount"] > baseline + 1:
            raise RuntimeError("restart loop")
        address = next(iter(info["NetworkSettings"]["Networks"].values()))["IPAddress"]
        trace = secrets.token_hex(16)
        conn = http.client.HTTPConnection(address, port, timeout=4)
        try:
            conn.request("GET", path, headers={"traceparent": f"00-{trace}-{secrets.token_hex(8)}-01"})
            response = conn.getresponse()
            body = response.read()
            if service == "jellyfin" and body.strip() != b"Healthy":
                continue
            if response.status != 200:
                continue
        except (OSError, http.client.HTTPException):
            continue
        finally:
            conn.close()
        if info["State"].get("Health", {}).get("Status", "healthy") != "healthy":
            continue
        if not logging:
            return
        time.sleep(0.5)
        lines = subprocess.check_output(["docker", "logs", "--since", "10s", info["Id"]],
                                        stderr=subprocess.STDOUT, timeout=10)
        if b"\x00" in lines:
            raise RuntimeError("unexpected NUL in logs")
        if f"request_complete trace_id={trace} status=200".encode() in lines:
            return
        raise RuntimeError("missing request ID in application logs")
    raise RuntimeError("readiness timeout")


def deploy(service):
    project, runtime, port, path = APPS[service]
    folder = (ROOT.parent / project).resolve()
    override = folder / "docker-compose.override.yml"
    if override.is_symlink() or any((folder / name).exists() for name in (
        "compose.override.yml", "compose.override.yaml", "docker-compose.override.yaml"
    )):
        raise RuntimeError("another Compose override is present")
    previous = override.read_bytes() if override.exists() else None
    data = json.loads(previous) if previous else {MARK: True, "services": {}}
    if data.get(MARK) is not True:
        raise RuntimeError("unmanaged override")
    source, key, value = FILES[runtime]
    content = (ROOT / source).read_bytes()
    target = ROOT / "releases" / hashlib.sha256(content).hexdigest() / Path(source).name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(content)
        target.chmod(0o644)
    if target.read_bytes() != content:
        raise RuntimeError("artifact hash mismatch")
    info = state(folder, service)
    if info["Image"] != docker(folder, "image", "inspect", info["Config"]["Image"], "-f", "{{.Id}}"):
        raise RuntimeError("image tag differs from running image")
    if any(v.startswith(key+"=") and v != key+"="+value for v in info["Config"]["Env"]):
        raise RuntimeError("existing runtime settings require a merge")
    spec = {"environment": {key: value}, "volumes": [f"{target}:/opt/request-log/{target.name}:ro"]}
    if data["services"].get(service) == spec and any(m["Source"] == str(target) for m in info["Mounts"]):
        verify(folder, service, port, path, True)
        return
    verify(folder, service, port, path, False)
    data["services"][service] = spec
    tmp = override.with_suffix(".tmp")
    up = ("compose", "up", "-d", "--no-deps", "--no-build", "--pull", "never", service)
    try:
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, override)
        docker(folder, "compose", "config", "-q")
        docker(folder, *up)
        verify(folder, service, port, path, True)
    except BaseException:
        if previous is None:
            override.unlink(missing_ok=True)
        else:
            tmp.write_bytes(previous)
            os.replace(tmp, override)
        docker(folder, *up)
        verify(folder, service, port, path, False)
        print(service, "rolled back", flush=True)
        raise


if __name__ == "__main__":
    for app in sys.argv[1:] or APPS:
        deploy(app)
        print(app, "verified", flush=True)
