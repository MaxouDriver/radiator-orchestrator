"""Load the pure engine without importing Home Assistant."""

import importlib.util
import sys
from pathlib import Path

_ENGINE = Path(__file__).parent.parent / "custom_components" / "radiator_orchestrator" / "engine.py"
_spec = importlib.util.spec_from_file_location("ro_engine", _ENGINE)
engine = importlib.util.module_from_spec(_spec)
sys.modules["ro_engine"] = engine
_spec.loader.exec_module(engine)
