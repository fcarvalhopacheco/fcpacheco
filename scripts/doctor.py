"""Check the project environment, without repairing global installations."""

import importlib
import os
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from jupyter_client.kernelspec import KernelSpecManager

assert sys.version_info[:2] == (3, 12)
assert Path(sys.prefix) == Path(os.environ["CONDA_PREFIX"])
assert Path(sys.executable).samefile(os.environ["QUARTO_PYTHON"])
print("Python", sys.version, sys.executable)
for program in ("typst", "quarto", "jupyter"):
    path = Path(shutil.which(program))
    assert path.is_relative_to(sys.prefix), (
        f"{program} should come from the active Pixi environment"
    )
    print(program, path)
for tool in [["quarto", "--version"], ["quarto", "typst", "--version"]]:
    subprocess.run(tool, check=True)
for module in (
    "ipykernel",
    "matplotlib.pyplot",
    "nbclient",
    "nbformat",
    "sqlite3",
    "yaml",
):
    importlib.import_module(module)
for name in (
    "jupyterlite-core",
    "jupyterlite-pyodide-kernel",
    "ipykernel",
    "matplotlib",
):
    print(name, version(name))
kernel = KernelSpecManager().get_kernel_spec("python3")
python = Path(shutil.which(kernel.argv[0]))
assert python.samefile(sys.executable), f"Unexpected Python kernel: {python}"
print("Kernel", kernel.argv)
subprocess.run(["quarto", "check", "jupyter"], check=True)
