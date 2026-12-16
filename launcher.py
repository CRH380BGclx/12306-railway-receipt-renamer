"""GUI and worker share one executable, but never a Tk interpreter."""
import sys
from pathlib import Path

# The locally installed source edition keeps its PDF reader next to the app.
vendor = Path(__file__).resolve().parent / "vendor"
if vendor.is_dir():
    sys.path.insert(0, str(vendor))

import diagnostics


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        from backend import worker_main
        raise SystemExit(worker_main(sys.argv[2]))
    else:
        from app import main
        main()
