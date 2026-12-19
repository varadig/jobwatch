#!/usr/bin/env python3
"""jobwatch multi-user gateway: sign-in (e-mail code, Google, Facebook) and one isolated jobwatch per user.
Run: python3 gateway.py  (settings: environment variables, see README-hosted.md)"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from jobwatch.gateway.server import main  # noqa: E402

if __name__ == "__main__":
    main()
