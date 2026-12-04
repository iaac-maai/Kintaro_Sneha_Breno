"""HouseGen: a seeded single-storey house layout generator for Rhino 8 / Grasshopper.

The package is plain Python (no Rhino imports) so it can be tested outside Rhino.
grasshopper/housegen_component.py turns the result into Rhino geometry.
"""
from .house import generate, House  # noqa: F401
from . import standards  # noqa: F401

__version__ = "0.1.0"
