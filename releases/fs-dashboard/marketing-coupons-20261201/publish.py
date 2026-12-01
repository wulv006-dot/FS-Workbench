"""Deploy with the marketing worker's existing locked publisher and rollback."""
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from prepare import HERE, SCOPE, TARGETS

def publisher():
    source = Path("/opt/fs-release-stage/traffic-source-tabs-20261019-v3/release_source_tabs.py")
    if hashlib.sha256(source.read_bytes()).hexdigest() != "78b4b054162a9cf578543f11bc6cea3b0041b535d49ea1c8f6059514f90e3466":
        raise ValueError("Existing publisher changed")
    spec = importlib.util.spec_from_file_location("release_source_tabs", source)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    adapter.SCOPE, adapter.TARGETS = SCOPE, TARGETS
    base = adapter.publisher()
    base.locks = base.ui_only_locks

    def restart(manifest, fence=None):
        if manifest["scope"] != SCOPE:
            raise ValueError("Unexpected scope")
        subprocess.run([sys.executable, "-m", "py_compile", TARGETS["market_worker.py"]], check=True)
        subprocess.run(["systemctl", "restart", "marketing-worker.service"], check=True)
        subprocess.run(["systemctl", "is-active", "--quiet", "marketing-worker.service"], check=True)
    base.restart_for = restart
    return base

if __name__ == "__main__":
    base = publisher()
    raw = (HERE / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    action = sys.argv[1]
    if action == "inspect":
        result = base.inspect(manifest, HERE)
    elif action == "apply" and len(sys.argv) == 4:
        result = base.apply(manifest, HERE, sys.argv[2], raw, sys.argv[3])
    elif action == "rollback" and len(sys.argv) == 4:
        result = base.rollback(Path(sys.argv[2]), sys.argv[3])
    else:
        raise ValueError("Expected inspect, apply SHA release-id, or rollback backup SHA")
    print(json.dumps(result))
