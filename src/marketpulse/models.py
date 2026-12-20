"""Typed event models for MarketPulse."""
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class MessageType(str, Enum):
    TICKER = "ticker"
    HEARTBEAT = "heartbeat"
    SUBSCRIPTIONS = "subscriptions"
    ERROR = "error"
    RECEIVED = "received"
    OPEN = "open"
    DONE = "done"
    MATCH = "match"
    CHANGE = "change"
    ACTIVATE = "activate"
    UNKNOWN = "unknown"


class ProductId(str, Enum):
    BTC_USD = "BTC-USD"
    ETH_USD = "ETH-USD"
    LTC_USD = "LTC-USD"
    BCH_USD = "BCH-USD"
    ETC_USD = "ETC-USD"


class BaseEvent(BaseModel):
    type: MessageType
    sequence: Optional[int] = None
    product_id: Optional[ProductId] = None
    time: Optional[datetime] = None


class TickerEvent(BaseEvent):
    type: Literal[MessageType.TICKER] = MessageType.TICKER
    trade_id: int
    price: Decimal = Field(..., description="Last trade price")
    size: Decimal = Field(..., description="Last trade size")
    bid: Decimal = Field(..., description="Best bid price")
    ask: Decimal = Field(..., description="Best ask price")
    volume: Decimal = Field(..., description="24h volume")
    open_24h: Decimal = Field(..., alias="open_24h", description="Opening price 24h ago")
    low_24h: Decimal = Field(..., alias="low_24h", description="Lowest price in 24h")
    high_24h: Decimal = Field(..., alias="high_24h", description="Highest price in 24h")
    low_52w: Decimal = Field(..., alias="low_52w", description="Lowest price in 52 weeks")
    high_52w: Decimal = Field(..., alias="high_52w", description="Highest price in 52 weeks")
    price_change_24h: Decimal = Field(..., alias="price_change_24h", description="Price change in 24h")
    price_percent_change_24h: Decimal = Field(..., alias="price_percent_change_24h", description="Price percent change in 24h")


class HeartbeatEvent(BaseEvent):
    type: Literal[MessageType.HEARTBEAT] = MessageType.HEARTBEAT
    last_trade_id: int
    product_id: ProductId
    sequence: int
    time: datetime


class SubscriptionEvent(BaseEvent):
    type: Literal[MessageType.SUBSCRIPTIONS] = MessageType.SUBSCRIPTIONS
    channels: list[dict[str, Any]]


class ErrorEvent(BaseEvent):
    type: Literal[MessageType.ERROR] = MessageType.ERROR
    message: str
    reason: Optional[str] = None


class Envelope(BaseModel):
    """Wrapper with receive timestamp."""
    received_at: datetime
    event: BaseEvent

    @classmethod
    def from_raw(cls, raw: str) -> "Envelope":
        import json
        message = json.loads(raw)
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            raise ValueError("Expected an object with a message type")

        msg_type = message.get("type")

        if msg_type == "error":
            raise ValueError(f"Exchange rejected request: {message.get('message', 'unknown')}")
        elif msg_type == "ticker":
            event = TickerEvent(**message)
        elif msg_type == "heartbeat":
            event = HeartbeatEvent(**message)
        elif msg_type == "subscriptions":
            event = SubscriptionEvent(**message)
        else:
            event = BaseEvent(**message)

        return cls(
            received_at=datetime.now(timezone.utc),
            event=event
        )

    def to_jsonl(self) -> str:
        import json
        data = {
            "received_at": self.received_at.isoformat(),
            "event": self.event.model_dump(mode="json")
        }
        return json.dumps(data) + "\n"