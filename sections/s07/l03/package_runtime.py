"""Build the direct-code Runtime ZIP from the pinned Linux ARM64 dependencies."""

import argparse
import hashlib
import importlib.metadata
import re
import zipfile
from pathlib import Path


def dependency_versions(directory):
    return {canonical(dist.metadata["Name"]): dist.version
            for dist in importlib.metadata.distributions(path=[str(directory)])}


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def build(directory, output):
    exercise = Path(__file__).resolve().parent
    pins = {canonical(name): version for name, version in re.findall(
        r"(?m)^([\w.-]+)==([^\s;]+)", (exercise / "runtime-deps.lock").read_text(encoding="utf-8"))}
    if dependency_versions(directory) != pins:
        raise ValueError("Install the exact versions from runtime-deps.lock into a new ARM64 directory")

    output = output.resolve()
    if output.is_relative_to(directory.resolve()):
        raise ValueError("Place the output ZIP outside the dependency directory")
    members = []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if path.is_symlink():
            raise ValueError("The dependency directory must not contain symbolic links")
        if (not path.is_file() or relative.parts[0] in {"bin", "Scripts", ".lock"}
                or "__pycache__" in relative.parts or path.suffix in {".pyc", ".pyo"}):
            continue
        if path.suffix == ".so":
            with path.open("rb") as stream:
                header = stream.read(20)
            if header[:6] != b"\x7fELF\x02\x01" or int.from_bytes(header[18:20], "little") != 183:
                raise ValueError("The dependency directory contains a native binary for a different platform")
        members.append((relative.as_posix(), path))

    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in [("main.py", exercise / "main.py"), *members]:
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    with output.open("rb") as stream:
        print("RUNTIME_CODE_ZIP_SHA256=" + hashlib.file_digest(stream, "sha256").hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dependencies", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    build(arguments.dependencies, arguments.output)
