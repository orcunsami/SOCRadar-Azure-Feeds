#!/usr/bin/env python3
"""Exercise the package download commands copied from triggerFirstRun."""
import json
import os
from pathlib import Path
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = Path(__file__).resolve().parents[1]
template = json.loads((REPO / "azuredeploy.json").read_text())
script = next(r["properties"]["scriptContent"] for r in template["resources"]
              if r.get("name") == "triggerFirstRun")
preflight = re.search(
    r'code=\$\(curl -sS -o /dev/null -w .*?\); \[ "\$code" = 200 \] \|\| \{.*?exit 1; \}',
    script).group(0)
download = re.search(
    r'curl -sSL -o /tmp/package\.zip "\$PACKAGE_URL"; python3 -c .*?; '
    r'echo "package downloaded: .*?"', script).group(0)


class NotFound(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"not a zip")

    def log_message(self, *_args):
        pass


def run(segment, url, path=None):
    if path:
        segment = segment.replace("/tmp/package.zip", path)
    env = os.environ.copy()
    for key in list(env):
        if key.lower().endswith("_proxy"):
            env.pop(key)
    env.update(PACKAGE_URL=url, NO_PROXY="*", no_proxy="*")
    return subprocess.run(["bash", "-c", "set -e\n" + segment], env=env,
                          capture_output=True, text=True, timeout=12)


def check(ok, message):
    if not ok:
        raise SystemExit("FAIL: " + message)


server = ThreadingHTTPServer(("127.0.0.1", 0), NotFound)
threading.Thread(target=server.serve_forever, daemon=True).start()
urls = {
    "DNS": "http://feeds-does-not-resolve.invalid/package.zip",
    "closed-port": "http://127.0.0.1:1/package.zip",
    "HTTP-404": f"http://127.0.0.1:{server.server_port}/package.zip",
}

for name, url in urls.items():
    result = run(preflight, url)
    if name == "DNS":
        check(result.returncode == 6 and "Could not resolve host" in result.stderr
              and "feeds-does-not-resolve.invalid" in result.stderr,
              f"preflight DNS: rc={result.returncode}, stderr={result.stderr!r}")
    elif name == "closed-port":
        check(result.returncode == 7 and "Failed to connect" in result.stderr,
              f"preflight port: rc={result.returncode}, stderr={result.stderr!r}")
    else:
        check(result.returncode != 0 and "HTTP 404" in result.stderr,
              f"preflight HTTP: rc={result.returncode}, stderr={result.stderr!r}")
    print(f"preflight {name}: rc={result.returncode}; stdout={result.stdout.strip()!r}; stderr={result.stderr.strip()!r}")

for name, url in urls.items():
    path = f"/tmp/feeds-package-error-test-{os.getpid()}.zip"
    result = run(download, url, path)
    expected = {"DNS": "Could not resolve host", "closed-port": "Failed to connect",
                "HTTP-404": "not a readable zip"}[name]
    check(result.returncode != 0 and expected in result.stderr,
          f"download {name}: rc={result.returncode}, stderr={result.stderr!r}")
    print(f"download {name}: rc={result.returncode}; stdout={result.stdout.strip()!r}; stderr={result.stderr.strip()!r}")

# Mutation proof: reverting only the fix makes the two network-cause assertions fail.
mutant = preflight.replace("curl -sS -o", "curl -s -o", 1)
mutant_failures = []
for name in ("DNS", "closed-port"):
    result = run(mutant, urls[name])
    if "Could not resolve host" not in result.stderr and "Failed to connect" not in result.stderr:
        mutant_failures.append(name)
check(mutant_failures == ["DNS", "closed-port"],
      f"reverted mutation was not caught: {mutant_failures}")
print("reverted -S mutation: FAIL as expected (DNS cause and port cause hidden)")
server.shutdown()
server.server_close()
print("package download error paths: OK")
