#!/usr/bin/env python3
"""Django's command-line utility for administrative tasks (100% offline runtime)."""
import os
import shutil
import sys


def _ensure_clean_django_runtime(root_dir: str) -> None:
    py_pkgs = os.path.join(root_dir, ".python_packages")
    if os.path.isdir(py_pkgs):
        conf_file = os.path.join(py_pkgs, "django", "conf", "__init__.py")
        if os.path.isfile(conf_file):
            try:
                with open(conf_file, "r", encoding="utf-8") as fh:
                    if "RemovedInDjango2028Warning" in fh.read():
                        shutil.rmtree(py_pkgs, ignore_errors=True)
            except Exception:
                pass

    if os.path.isdir(py_pkgs) and py_pkgs not in sys.path:
        sys.path.insert(0, py_pkgs)

    try:
        import django  # noqa: F401
        from django.core.management import execute_from_command_line  # noqa: F401
    except Exception as exc:
        raise RuntimeError(
            "Django 5.1.9 runtime not found locally in .python_packages or Python environment."
        ) from exc


def _load_local_dotenv(root_dir: str) -> None:
    env_path = os.path.join(root_dir, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for line in fh:
                raw = line.strip()
                if not raw or raw.startswith("#") or "=" not in raw:
                    continue
                k, v = raw.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


def main() -> None:
    root_dir = os.path.dirname(os.path.abspath(__file__))
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)
    _ensure_clean_django_runtime(root_dir)
    _load_local_dotenv(root_dir)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "campusvault_django.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
