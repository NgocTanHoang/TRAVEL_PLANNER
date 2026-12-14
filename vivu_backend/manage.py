#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys
from pathlib import Path


def _bootstrap_paths() -> None:
    backend_dir = Path(__file__).resolve().parent
    repo_root = backend_dir.parent
    for path in (backend_dir, repo_root):
        path_str = str(path)
        if path_str not in sys.path:
            sys.path.insert(0, path_str)


def main():
    """Run administrative tasks."""
    _bootstrap_paths()
    if sys.argv[1:2] == ["test"]:
        os.environ["VIVU_OFFLINE_TESTS"] = "1"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vivu_core.settings")

    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
