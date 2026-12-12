# Progress

Day 1 (2026-12-10): live collector, seven passing offline tests, CI configured. Live smoke test captured 33 messages in five seconds.

Day 2 (2026-12-10): typed Pydantic models (TickerEvent, HeartbeatEvent, SubscriptionEvent, ErrorEvent), SQLite storage with deduplication on (event_type, product_id, trade_id, sequence), 21 passing tests. Collector now stores validated events with duplicate detection.

Next: reconnection, stale-feed monitoring and failure tests.