"""NaijaHindsight — on-call agent for Nigerian data platforms."""

from .engine import Catalog, Incident, Memory, blast_radius, investigate, parse_incident

__version__ = "0.2.0"
__all__ = ["Catalog", "Incident", "Memory", "blast_radius", "investigate",
           "parse_incident", "__version__"]
