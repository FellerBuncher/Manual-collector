"""Runs first in the packaged Windows program: unpacks the libraries that windows.spec compressed.

They go where PyInstaller unpacks the rest, so they are removed with it when the program closes.
"""

import importlib
import os
import sys
import tarfile

archive = os.path.join(sys._MEIPASS, "libraries.tar.xz")
with tarfile.open(archive, "r:xz") as tar:
    tar.extractall(sys._MEIPASS, filter="data")
os.unlink(archive)
importlib.invalidate_caches()
