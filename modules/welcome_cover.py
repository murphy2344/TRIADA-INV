"""Load the bundled monochrome artwork once, independent of the working directory."""
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def render() -> bytes:
    return (Path(__file__).resolve().parent / "assets" / "welcome.jpg").read_bytes()
