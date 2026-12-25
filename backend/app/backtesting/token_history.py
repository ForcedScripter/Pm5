"""Conservative conversion of Data API v2 time buckets for coarse replay."""
import datetime as dt
from decimal import Decimal


async def token_minutes(fetch, client, host, token, start, duration):
    end = start + duration
    data = await fetch(client, f"{host.rstrip('/')}/v2/prices-history", {
        "token_id": token, "start": start, "end": end, "bucket_seconds": 60,
    })
    if data.get("pagination", {}).get("has_more"):
        raise ValueError("unexpected pagination in a single market window")
    prices = {}
    for point in data["data"]:
        # Resolution 0 can include a terminal outcome, even before scheduled close.
        if point.get("resolution_seconds") != 60:
            continue
        stamp = int(point["timestamp"])
        if stamp < start or stamp + 60 >= end or stamp % 60:
            continue
        value = Decimal(str(point["price"]))
        if value.is_finite() and 0 < value < 1:
            prices[stamp + 60] = value
    return [{"token_id": token, "ts": dt.datetime.fromtimestamp(t, dt.UTC), "price": prices[t]}
            for t in sorted(prices)]
