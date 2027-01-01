import queue
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from geniusctl.devices import (FlexRadioClient, PowerGeniusClient, TunerGeniusClient, dbm_to_watts,  # noqa: E402
                               return_loss_to_swr)
from geniusctl.protocol import parse_key_values  # noqa: E402
import simulator  # noqa: E402


class ConversionTests(unittest.TestCase):
    def test_dbm_to_watts(self):
        self.assertAlmostEqual(dbm_to_watts(60.0), 1000.0, places=3)
        self.assertAlmostEqual(dbm_to_watts(40.0), 10.0, places=3)
        self.assertEqual(dbm_to_watts(30.0, floor_dbm=30.0), 0.0)
        self.assertEqual(dbm_to_watts("junk"), 0.0)

    def test_return_loss_to_swr(self):
        self.assertEqual(return_loss_to_swr(-60), 1.0)
        self.assertAlmostEqual(return_loss_to_swr(-9.54), 2.0, places=2)
        self.assertAlmostEqual(return_loss_to_swr(9.54), 2.0, places=2)
        self.assertAlmostEqual(return_loss_to_swr(-20.83), 1.2, places=2)

    def test_parse_key_values(self):
        kv = parse_key_values(" fwd=21.42 swr=-60.0000 flexA=FLEX-8600 flexB= relayC1=44")
        self.assertEqual(kv, {"fwd": 21.42, "swr": -60.0, "flexA": "FLEX-8600", "flexB": "",
                              "relayC1": 44})


class RelayKnobTests(unittest.TestCase):
    def test_drag_and_wheel(self):
        import tkinter as tk
        from geniusctl.widgets import RelayKnob
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        try:
            changes = []
            k = RelayKnob(root, "C1", on_change=changes.append)
            k.pack()
            root.update()
            k.set(100)
            k.event_generate("<ButtonPress-1>", x=20, y=30)  # disabled: ignored
            k.event_generate("<B1-Motion>", x=20, y=10)
            k.event_generate("<ButtonRelease-1>", x=20, y=10)
            self.assertEqual((k.value, changes), (100, []))
            k.set_enabled(True)
            k.event_generate("<ButtonPress-1>", x=20, y=30)
            k.event_generate("<B1-Motion>", x=20, y=20)  # up 10 px = +5 steps
            self.assertTrue(k.dragging)
            k.set(7)  # status updates don't move it while dragging
            k.event_generate("<B1-Motion>", x=20, y=40)  # down 10 px from start = -5
            k.event_generate("<ButtonRelease-1>", x=20, y=40)
            self.assertEqual(k.value, 95)
            self.assertEqual(changes[0], 105)
            k.event_generate("<MouseWheel>", delta=120, x=20, y=20)
            k.event_generate("<Button-5>", x=20, y=20)
            self.assertEqual(changes[-2:], [96, 95])
            k.set(254)
            k.event_generate("<ButtonPress-1>", x=20, y=30)
            k.event_generate("<B1-Motion>", x=20, y=0)  # clamps at 255
            k.event_generate("<ButtonRelease-1>", x=20, y=0)
            self.assertEqual(k.value, 255)
        finally:
            root.destroy()


class TunerDecodeTests(unittest.TestCase):
    # Captured from a real 3WAY TGXL (firmware 1.2.44) on ANT 1.
    REAL = ("fwd=23.30 peak=23.77 max=63.00 swr=-60.0000 pttA=0 bandA=6 modeA=1 flexA=WS7M-6600 "
            "freqA=14074.000 bypassA=0 bypassRxA=0 antA=0 pttB=0 bandB=0 modeB=0 flexB= freqB=0.000 "
            "bypassB=0 bypassRxB=0 antB=0 state=1 active=1 tuning=0 bypass=0 ag=0 relayC1=16 "
            "relayL=8 relayC2=4")

    def test_antenna_is_zero_based_on_wire(self):
        c = TunerGeniusClient(queue.Queue())
        for wire, shown in (("0", 1), ("1", 2), ("2", 3)):
            st = c.decode_status(parse_key_values(self.REAL.replace("antA=0", f"antA={wire}")))
            self.assertEqual(st["antenna"], shown)
        st = c.decode_status(parse_key_values(self.REAL))
        self.assertEqual((st["c1"], st["l"], st["c2"]), (16, 8, 4))
        self.assertTrue(st["operate"])
        self.assertFalse(st["bypass"])


class AmpDecodeTests(unittest.TestCase):
    def test_temperature_is_converted_to_fahrenheit(self):
        decode = PowerGeniusClient(queue.Queue()).decode_status
        self.assertAlmostEqual(decode({"temp": "22.6"})["temp_f"], 72.68)
        self.assertEqual(decode({"temp": 100})["temp_f"], 212)
        self.assertEqual(decode({"temp": 0})["temp_f"], 32)
        for missing in ({}, {"temp": ""}, {"temp": "N/A"}):
            self.assertIsNone(decode(missing)["temp_f"])


class SimulatorRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared = simulator.Shared(tx_every=1000, tx_len=0)
        cls.servers = [simulator.serve("tgxl", "127.0.0.1", 0, cls.shared),
                       simulator.serve("pgxl", "127.0.0.1", 0, cls.shared),
                       simulator.serve("flex", "127.0.0.1", 0, cls.shared)]

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()

    def _wait(self, q, predicate, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                ev = q.get(timeout=0.1)
            except queue.Empty:
                continue
            if predicate(ev):
                return ev
        self.fail("timed out waiting for event")

    def test_tgxl_commands(self):
        q = queue.Queue()
        c = TunerGeniusClient(q)
        c.start("127.0.0.1", self.servers[0].server_address[1], poll_interval=0.1)
        try:
            ev = self._wait(q, lambda e: e.kind == "connected")
            self.assertEqual(ev.data["firmware"], "1.2.44")
            self._wait(q, lambda e: e.kind == "status")
            c.select_antenna(3)
            self._wait(q, lambda e: e.kind == "status" and e.data["antenna"] == 3)
            c.set_bypass(True)
            self._wait(q, lambda e: e.kind == "status" and e.data["bypass"])
            c.set_bypass(False)
            c.tune()
            ev = self._wait(q, lambda e: e.kind == "status" and e.data["tuning"])
            self.assertGreater(ev.data["fwd_w"], 0)
        finally:
            c.stop()

    def test_tgxl_manual_relay_moves(self):
        q = queue.Queue()
        c = TunerGeniusClient(q)
        c.start("127.0.0.1", self.servers[0].server_address[1], poll_interval=0.1)
        try:
            self._wait(q, lambda e: e.kind == "connected")
            # (an earlier test may have left the simulated tuner mid-tune)
            start = self._wait(q, lambda e: e.kind == "status" and not e.data["tuning"],
                               timeout=6).data
            c1, l = start["c1"], start["l"]
            up = min(5, 255 - c1)
            c.move_relay(0, up)
            c.move_relay(1, 3)
            c.move_relay(1, -3)  # cancels out: nothing is sent for L
            self._wait(q, lambda e: e.kind == "status" and e.data["c1"] == c1 + up, timeout=5)
            deadline = time.monotonic() + 3
            while c.relay_moves_pending() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(c.relay_moves_pending())
            st = self._wait(q, lambda e: e.kind == "status").data
            self.assertEqual((st["c1"], st["l"]), (c1 + up, l))
            c.move_relay(0, -up)  # and back
            self._wait(q, lambda e: e.kind == "status" and e.data["c1"] == c1, timeout=5)
            events = []
            while not q.empty():
                events.append(q.get_nowait())
            self.assertFalse([e for e in events if e.kind == "log" and "tune relay" in e.text])
        finally:
            c.stop()

    def test_pgxl_operate(self):
        q = queue.Queue()
        c = PowerGeniusClient(q)
        c.start("127.0.0.1", self.servers[1].server_address[1], poll_interval=0.1)
        try:
            self._wait(q, lambda e: e.kind == "connected")
            ev = self._wait(q, lambda e: e.kind == "status")
            self.assertEqual(ev.data["state"], "STANDBY")
            c.set_operate(True)
            self._wait(q, lambda e: e.kind == "status" and e.data["state"] == "IDLE")
            c.set_operate(False)
            self._wait(q, lambda e: e.kind == "status" and e.data["state"] == "STANDBY")
        finally:
            c.stop()

    def test_flex_rf_power(self):
        q = queue.Queue()
        c = FlexRadioClient(q)
        c.start("127.0.0.1", self.servers[2].server_address[1])
        try:
            self._wait(q, lambda e: e.kind == "connected")
            ev = self._wait(q, lambda e: e.kind == "info")
            self.assertEqual(ev.data["model"], "FLEX-6600")
            ev = self._wait(q, lambda e: e.kind == "status")
            self.assertEqual(ev.data["rfpower"], self.shared.rfpower)
            c.set_rf_power(37)
            self._wait(q, lambda e: e.kind == "status" and e.data["rfpower"] == 37)
            self.assertTrue(c.handle)
            c.set_tune_power(22)
            self._wait(q, lambda e: e.kind == "status" and e.data["tunepower"] == 22)
            c.set_tune(True)
            self._wait(q, lambda e: e.kind == "status" and e.data["tune"])
            c.set_tune(False)
            self._wait(q, lambda e: e.kind == "status" and not e.data["tune"])
            self.assertEqual(c.tx_slice(), (0, self.shared.freq_mhz))
            c.tune_slice(0, 7.01)
            self._wait(q, lambda e: e.kind == "status" and abs(e.data["freq_mhz"] - 7.01) < 1e-6)
            self.assertEqual(c.tx_slice(), (0, 7.01))
        finally:
            c.stop()


class FlexDecodeTests(unittest.TestCase):
    # Captured from a real FLEX-6600 (SmartSDR 4.3.16): status arrives in parts.
    LINES = ["S6016AA69|transmit tx_rf_power_changes_allowed=1 tune=0 tune_mode=single_tone "
             "mon_available=1 max_power_level=100 ptt_mic_override=0",
             "S6016AA69|transmit freq=14.050010 rfpower=23 tunepower=15 tx_slice_mode=CW"]

    def test_merges_partial_transmit_status(self):
        q = queue.Queue()
        c = FlexRadioClient(q)
        c._handle_line("H6016AA69")
        for line in self.LINES:
            c._handle_line(line)
        events = [q.get_nowait() for _ in range(q.qsize())]
        st = [e for e in events if e.kind == "status"][-1].data
        self.assertEqual((st["rfpower"], st["max_power"], st["tunepower"]), (23, 100, 15))
        self.assertTrue(st["changes_allowed"])
        self.assertEqual(st["mode"], "CW")
        self.assertEqual(c.handle, "6016AA69")

    def test_slice_tracking(self):
        c = FlexRadioClient(queue.Queue())
        c._handle_line("S6016AA69|slice 0 in_use=1 RF_frequency=14.012310 tx=1 mode=CW")
        c._handle_line("S6016AA69|slice 1 in_use=1 RF_frequency=7.074000 tx=0 mode=DIGU")
        self.assertEqual(c.tx_slice(), (0, 14.01231))
        c._handle_line("S6016AA69|slice 0 RF_frequency=14.020000")  # partial update
        self.assertEqual(c.tx_slice(), (0, 14.02))
        c._handle_line("S6016AA69|slice 0 tx=0")
        c._handle_line("S6016AA69|slice 1 tx=1")
        self.assertEqual(c.tx_slice(), (1, 7.074))
        c._handle_line("S6016AA69|slice 1 in_use=0")
        self.assertIsNone(c.tx_slice())

    def test_parse_info(self):
        from geniusctl.devices import parse_flex_info
        info = parse_flex_info('model="FLEX-6600",name="WS7M-6600",num_tx=1,location=""')
        self.assertEqual(info["model"], "FLEX-6600")
        self.assertEqual(info["name"], "WS7M-6600")
        self.assertEqual(info["location"], "")


if __name__ == "__main__":
    unittest.main()
