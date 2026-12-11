"""
jev_integration – Layer 3 Jev (TypeSafe AI System One) Decision Intelligence Engine.

Uses Jev solely for structured maintenance prioritization and decision making over
verified hardware/ML state—never for fabricating physical metrics or RUL values.
Automatically falls back to deterministic decision logic when Jev is unavailable.
"""

from .jev_client import JevClient
from .jev_state_builder import build_jev_state
from .jev_questions import build_maintenance_questions
from .jev_decision_engine import evaluate_maintenance_decisions

__all__ = [
    "JevClient",
    "build_jev_state",
    "build_maintenance_questions",
    "evaluate_maintenance_decisions",
]
