"""Shortcut:  python run.py   -> runs the pipeline on startup_pitch.txt"""
import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
from vc_firm.main import run  # noqa: E402

if __name__ == "__main__":
    run()
