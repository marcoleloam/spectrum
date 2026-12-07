"""Run every tests/test_*.py with the stdlib runner (pytest is not required)."""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
failed = []
for path in sorted(here.glob("test_*.py")):
    print(f"== {path.name}", flush=True)
    if subprocess.run([sys.executable, "-B", str(path)]).returncode != 0:
        failed.append(path.name)
print("\nALL OK" if not failed else f"\nFAILED: {', '.join(failed)}")
sys.exit(1 if failed else 0)
