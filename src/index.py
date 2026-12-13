"""Vercel entrypoint for the JobPilot FastAPI application."""

from pathlib import Path
import sys

# The application is packaged under the src/ layout.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from jobpilot.main import app  # noqa: E402
