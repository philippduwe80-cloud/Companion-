from pathlib import Path
import platform
import sys
import tomllib

BASE_DIR = Path(__file__).resolve().parents[2]

with open(BASE_DIR / "config" / "node.toml", "rb") as f:
    node = tomllib.load(f)

print("=" * 45)
print("COMPANION - NODE STATUS")
print("=" * 45)
print(f"Node ID:       {node['node_id']}")
print(f"Device:        {node['device_model']}")
print(f"Role:          {node['role']}")
print(f"Architecture:  {platform.machine()}")
print(f"Python:        {sys.version.split()[0]}")
print(f"Operating OS:  {platform.system()} {platform.release()}")
print(f"Project:       {BASE_DIR}")
print("=" * 45)

for folder in ("data", "logs", "runtime"):
    path = BASE_DIR / folder
    print(f"{folder:12} {'OK' if path.is_dir() and path.exists() else 'MISSING'}")
