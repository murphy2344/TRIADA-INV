"""One bounded Yahoo stream per process, shared by visible Mini App screens."""
import asyncio
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_leases = {}
_ticks = {}
_running = False


def _accept(message):
    try:
        symbol = message["id"]
        stamp = int(message["time"]) / 1000
        price = float(message["price"])
        if not math.isfinite(price) or price <= 0 or not -10 <= time.time() - stamp <= 120:
            return
        change = message.get("changePercent", message.get("change_percent"))
        pct = float(change) if change is not None else None
        tick = dict(symbol=symbol, price=price, observed_at=datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                    day_change_pct=pct if pct is not None and math.isfinite(pct) else None,
                    source="Yahoo Finance")
        with _lock:
            if symbol in _leases and stamp >= _ticks.get(symbol, (0,))[0]:
                _ticks[symbol] = (stamp, tick)
    except (ValueError, KeyError, TypeError, OverflowError):
        return


def _active():
    now = time.monotonic()
    with _lock:
        for key in list(_leases):
            if _leases[key] <= now:
                _leases.pop(key)
                _ticks.pop(key, None)
        return set(_leases)


async def _listen():
    from yfinance import AsyncWebSocket

    async with AsyncWebSocket(verbose=False) as socket:
        subscribed = _active()
        if not subscribed:
            return
        await socket.subscribe(sorted(subscribed))
        listener = asyncio.create_task(socket.listen(message_handler=_accept))
        try:
            while not listener.done():
                await asyncio.sleep(2)
                wanted = _active()
                if not wanted:
                    break
                if subscribed - wanted:
                    await socket.unsubscribe(sorted(subscribed - wanted))
                if wanted - subscribed:
                    await socket.subscribe(sorted(wanted - subscribed))
                subscribed = wanted
        finally:
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)


def _worker():
    global _running
    retry = 5
    while True:
        try:
            asyncio.run(_listen())
            retry = 5
        except Exception as exc:
            if retry == 5:
                logger.warning("Mini App quote stream unavailable (%s), using snapshots", type(exc).__name__)
            retry = min(60, retry * 2)
        _active()
        with _lock:
            if not _leases:
                _running = False
                return
        time.sleep(retry)


def read(symbols):
    global _running
    requested = list(dict.fromkeys(symbols))
    if not 1 <= len(requested) <= 32 or any(not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=-]{0,14}", s) for s in requested):
        raise ValueError("invalid_symbols")
    _active()
    with _lock:
        for symbol in requested:
            if symbol in _leases or len(_leases) < 96:
                _leases[symbol] = time.monotonic() + 22
        if not _running:
            _running = True
            threading.Thread(target=_worker, name="miniapp-prices", daemon=True).start()
        return [_ticks[s][1] for s in requested if s in _ticks and time.time() - _ticks[s][0] <= 120]
