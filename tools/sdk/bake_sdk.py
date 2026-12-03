#!/usr/bin/env python3
"""BAKE SDK entry point: python bake_sdk.py (or double-click BAKE_SDK.bat)."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from sdk.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
