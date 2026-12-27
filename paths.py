"""Pasta do programa: onde fica o .exe, ou o código quando roda pelo Python."""
import sys
from pathlib import Path

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
