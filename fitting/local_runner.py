"""One local, explicitly requested accelerator fit in a disposable process."""

import os
import re
import signal
import sys
from pathlib import Path


def main():
    from avatar_worker import fit
    from contract import HOST, write_json

    os.umask(0o077)
    job = Path(sys.argv[1])
    if (
        not job.is_absolute()
        or job.is_symlink()
        or job.parent.name != "jobs"
        or job.parent.parent.name != HOST
        or not re.fullmatch("[0-9a-f]{32}", job.name)
    ):
        raise SystemExit("Invalid local work directory")
    if (job / "cancel").exists():
        return
    # Also bound an orphan if the controlling service is unexpectedly killed.
    timeout = int(sys.argv[2])
    if not 16 <= timeout <= 3600:
        raise SystemExit("Invalid fitting timeout")
    signal.alarm(timeout)
    try:
        fit(job, backend=HOST, host_timeout=timeout)
    except TimeoutError:
        write_json(job / "failed.json", {"reason": "timeout"})
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    main()
