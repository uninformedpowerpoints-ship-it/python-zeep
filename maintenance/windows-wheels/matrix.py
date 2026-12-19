"""Run independent Zeep wheel probes in isolated uv environments."""

import argparse
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

# PyPI wheel URLs and SHA-256 digests from /pypi/zeep/{version}/json.
BASELINE = (
    "https://files.pythonhosted.org/packages/b5/87/"
    "5c1d29f52fc32da98b75dc8a681cd0de78c9cfd5c10493cd7fb730e1d4b0/"
    "zeep-4.3.3-py3-none-any.whl"
    "#sha256=5adfae35582848819f8bb97b6ea9f1a34a2d4851a539f830e14dbab09961dd18"
)
RELEASE = (
    "https://files.pythonhosted.org/packages/dc/ad/"
    "894c2d6408f49e6f5be1dad968f03111515cadaa92b40852aca7d89744bf/"
    "zeep-5.0.0-py3-none-any.whl"
    "#sha256=a4999880b11e9efb45dd4446bbd4252a49dfcbdee77c238d02ecde214c8cd979"
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "versions", nargs="*", default=["3.11", "3.12", "3.13", "3.14", "3.15"]
    )
    parser.add_argument(
        "--exclude-newer", help="Resolve dependencies as of a UTC date or time"
    )
    parser.add_argument(
        "--strict", action="store_true", help="Fail on known issues too"
    )
    args = parser.parse_args()
    probe = Path(__file__).resolve().with_name("probe.py")
    cmd = [
        "uv",
        "run",
        "--isolated",
        "--no-config",
        "--no-env-file",
        "--no-build",
        "--default-index",
        "https://pypi.org/simple",
        "--quiet",
    ]
    if args.exclude_newer:
        cmd += ["--exclude-newer", args.exclude_newer]
    env = os.environ.copy()
    for key in (
        "UV_INDEX",
        "UV_INDEX_URL",
        "UV_EXTRA_INDEX_URL",
        "UV_FIND_LINKS",
        "UV_DEFAULT_INDEX",
    ):
        env.pop(key, None)
    print(platform.system(), platform.release(), platform.machine(), flush=True)
    subprocess.run(["uv", "--version"], check=True)
    known = False
    for minor in args.versions:
        with tempfile.TemporaryDirectory() as tmp:
            for phase, dependency in (
                ("seed", f"zeep @ {BASELINE}"),
                ("base", f"zeep @ {RELEASE}"),
                ("async", f"zeep[async] @ {RELEASE}"),
            ):
                print(f"--- Python {minor} / {phase}", flush=True)
                run = subprocess.run(
                    cmd
                    + [
                        "--python",
                        minor,
                        "--with",
                        dependency,
                        "python",
                        "-I",
                        str(probe),
                        phase,
                        minor,
                    ],
                    cwd=tmp,
                    env=env,
                )
                if phase == "base" and run.returncode == 10:
                    known = True
                elif run.returncode:
                    sys.exit(f"Probe or setup failed on Python {minor} ({phase})")
    if args.strict and known:
        sys.exit("Strict mode: known failures present")


if __name__ == "__main__":
    main()
