import time
import unittest
from unittest.mock import patch

from modules import miniapp_ticks as stream


class PriceTests(unittest.TestCase):
    def setUp(self):
        for name, value in (("_running", True), ("_leases", {}), ("_ticks", {})):
            swap = patch.object(stream, name, value)
            swap.start()
            self.addCleanup(swap.stop)

    def test_only_confirmed_recent_prices(self):
        now = int(time.time() * 1000)
        self.assertEqual(stream.read(["AAPL"]), [])
        for price in (-1, float("nan"), 0, None):
            stream._accept(dict(id="AAPL", price=price, time=now))
        stream._accept(dict(id="AAPL", price=1, time=now - 121000))
        stream._accept(dict(id="OTHER", price=1, time=now))
        self.assertEqual(stream._ticks, {})
        stream._accept(dict(id="AAPL", price=32, time=str(now), changePercent=-2))
        stream._accept(dict(id="AAPL", price=31, time=now - 1000))
        result = stream.read(["AAPL", "AAPL"])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["price"], 32)
        self.assertEqual(result[0]["day_change_pct"], -2)
        stream._leases["AAPL"] = 0
        self.assertEqual(stream.read(["AAPL"]), [])

    def test_input_and_capacity(self):
        for symbols in ([], [""], ["a b"], ["../../"], ["A" * 16], [str(i) for i in range(33)]):
            with self.assertRaises(ValueError):
                stream.read(symbols)
        for i in range(120):
            stream.read([f"T{i}"])
        self.assertLessEqual(len(stream._leases), 96)


class DiscoveryTests(unittest.TestCase):
    def test_dynamic_issuer_search(self):
        from modules import miniapp_terminal as terminal
        rows = [("XYZ", "Orbit Corp", terminal._sound("Orbit Corp"))]
        with patch.object(terminal, "_directory", rows), patch.object(terminal, "_refresh_after", float("inf")), \
             patch.object(terminal, "_provider_search", side_effect=RuntimeError):
            for query in ("орбит", "ORBIT", "XYZ"):
                self.assertEqual(terminal.search_symbols(query, "stocks")[0]["symbol"], "XYZ")
        self.assertEqual(terminal._sound("антропик"), terminal._sound("Anthropic"))
