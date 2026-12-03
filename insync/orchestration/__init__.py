"""Evidence-backed alert routing; transport and delivery are separate adapters."""

from .service import Orchestrator

__all__ = ["Orchestrator"]
