"""Limit concurrent batch work within one scheduler event loop."""
import asyncio
import gc
import logging
import sys
import time
from weakref import WeakKeyDictionary

from modules.ops_resources import CG, MIB, memory_mib

HEAVY = frozenset({
    "morning", "evening", "weekly", "monthly", "market_snapshot",
    "earnings_today", "earnings_digest", "earnings_week", "sector_heatmap",
    "sector_performance", "technical_alerts", "global_market_leaders",
    "screener_breakouts", "screener_top_movers", "filings_13f", "cot_report",
})
_locks = WeakKeyDictionary()
_last_cleanup = 0.0
logger = logging.getLogger(__name__)


def batch_lock():
    loop = asyncio.get_running_loop()
    if loop not in _locks:
        _locks[loop] = asyncio.Lock()
    return _locks[loop]


def under_pressure(used):
    try:
        cap = int((CG / "memory.max").read_text())
        return used is not None and cap > 0 and used * MIB >= .80 * cap
    except (OSError, ValueError):
        return False


def reclaim(pressure):
    market = sys.modules.get("modules.miniapp_market")
    if pressure and market and hasattr(market, "shrink_cache"):
        market.shrink_cache()
    gc.collect()
    if sys.platform.startswith("linux"):
        import ctypes
        trim = getattr(ctypes.CDLL(None), "malloc_trim", None)
        if trim:
            trim(0)


async def cleanup(job_id):
    global _last_cleanup
    try:
        before = memory_mib()
        pressure = under_pressure(before)
        now = time.monotonic()
        if job_id not in HEAVY and (not pressure or now - _last_cleanup < 60):
            return
        _last_cleanup = now
        await asyncio.to_thread(reclaim, pressure)
        logger.info("JOB_CLEANUP job=%s pressure=%s before_mib=%s after_mib=%s",
                    job_id, pressure, before, memory_mib())
    except Exception as exc:
        # Cleanup must never mask the job result or exception.
        logger.warning("JOB_CLEANUP skipped=%s", type(exc).__name__)
