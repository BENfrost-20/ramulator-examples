"""Redirect the existing suite runner's latest pointer into managed scratch."""
import os
from pathlib import Path

if os.environ.get('HLS_SCRATCH_RESULTS'):
    try:
        import tools.execution

        tools.execution.RESULTS = Path(os.environ['HLS_SCRATCH_RESULTS'])
    except Exception as exc:
        # Startup-hook errors must not silently fall back to repository scratch.
        raise SystemExit('Cannot redirect HLS scratch: ' + str(exc))
