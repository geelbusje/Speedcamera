Attempting to perform the InitializeDefaultDrives operation on the 'FileSystem' provider failed.
"""Build the standalone QNAP Container Station application."""
import ast
import base64
import sys
import re
import zlib
from pathlib import Path

root = Path(__file__).resolve().parent
compose = root / "straatmeter.yml"
# Preserve the existing pairing so Open-NAS.cmd stays valid after an update.
digest = re.search(r"ACCESS_HASH: '([0-9a-f]{64})'", compose.read_text(encoding="utf-8"))[1]
html = (root / "nas.html").read_bytes()
source = (root / "nas.py").read_text(encoding="utf-8")
version_function = next(node for node in ast.parse(source).body
                        if isinstance(node, ast.FunctionDef) and node.name == "site_version")
namespace = {}
exec(compile(ast.Module(body=[version_function], type_ignores=[]), "nas.py", "exec"), namespace)
label = namespace["site_version"](root)
html = html.replace(b"GitHub-versie onbekend", ("GitHub-versie " + label).encode())
source = source.replace("from offline_video import VideoImport", (root / "offline_video.py").read_text(encoding="utf-8"), 1)
source = source.replace("from hub_address import hub_address", (root / "hub_address.py").read_text(encoding="utf-8"), 1)
source = source.replace("PAGE = None  # Embedded by buildnas.py", f"PAGE = {html!r}", 1)
compile(source, "nas.py", "exec")
bundle = base64.b64encode(zlib.compress(source.encode("utf-8"))).decode("ascii")
(root / "straatmeter-pakket.txt").write_text(bundle + "\n", encoding="utf-8")
host = "--host" in sys.argv
network = 'network_mode: host' if host else 'ports:\n      - "0.0.0.0:8765:8765"'
hint = '\n      HUB_HINT: "192.168.68.104"'
arp_mount = "" if host else "\n      - /proc/1/net/arp:/run/qnap-arp:ro"
arp_setting = "" if host else '\n      HUB_ARP_TABLE: "/run/qnap-arp"'
if host:
    compose = root / "straatmeter-host.yml"
compose.write_text(f"""version: "3.8"
services:
  straatmeter:
    image: python:3.12-slim
    restart: unless-stopped
    {network}
    volumes:
      - opslag:/data{arp_mount}
      - /share/Public/FTP-HomeHub:/video-source:ro
    security_opt:
      - no-new-privileges:true
    cap_drop: [ALL]
    environment:
      ACCESS_HASH: '{digest}'
      HUB_VERIFY_MAC: "1"{hint}{arp_setting}
      PYTHONUNBUFFERED: "1"
      PYTHONDONTWRITEBYTECODE: "1"
      VIDEO_FOLDER: "/video-source"
      VIDEO_CHANNEL: "1"
      VIDEO_SCAN_SECONDS: "15"
    command:
      - python
      - -c
      - |
        import base64,zlib
        exec(zlib.decompress(base64.b64decode('{bundle}')))
volumes:
  opslag: {{}}
""", encoding="utf-8")

