"""Read non-secret deployment options from an optional external JSON file."""
from functools import lru_cache
import json
import os
from pathlib import Path


@lru_cache(maxsize=1)
def options():
    name = os.environ.get("AVATAR_CONFIG")
    if not name:
        return {}
    file = Path(name).expanduser()
    if not file.is_file() or file.stat().st_size > 65536:
        raise ValueError("Check the deployment configuration file.")
    value = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Deployment configuration must be a JSON object.")
    if any(key.lower().endswith(("api_key", "token", "password", "secret")) for key in value):
        raise ValueError("Use the provider environment or a separate credentials file.")
    return value


def setting(key, default):
    return options().get(key, default)


def workdir():
    return Path(setting("work_dir", str(Path(__file__).resolve().parent / "work"))).expanduser()
