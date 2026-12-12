"""MarketPulse: inspectable market data infrastructure."""
from .connection import set_connector, get_connector

__all__ = ["set_connector", "get_connector"]
