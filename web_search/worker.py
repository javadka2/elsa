"""Isolated-mode entry point: only the repository root is added to sys.path."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from web_search.__main__ import main
if __name__ == "__main__":
    main()
