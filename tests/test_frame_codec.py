import socket
import threading
import time
import unittest

from common import frame_codec as fc
from common.constants import MAX_FRAME_TO_SERVER, TYPE_AUDIO, TYPE_JSON


class FrameCodecTest(unittest.TestCase):
    def setUp(self):
        self.a, self.b = socket.socketpair()

    def tearDown(self):
        self.a.close()
        self.b.close()

    # T1: split and merged frames
    def test_frame_arrives_byte_by_byte(self):
        raw = fc.encode_frame(TYPE_JSON, fc.encode_json({"action": "ping", "req_id": 1}))

        def trickle():
            for i in range(len(raw)):
                self.a.sendall(raw[i:i + 1])
                time.sleep(0.001)
        threading.Thread(target=trickle).start()
        ftype, payload = fc.read_frame(self.b, MAX_FRAME_TO_SERVER, idle_timeout=2)
        self.assertEqual(ftype, TYPE_JSON)
        self.assertEqual(fc.decode_json(payload)["action"], "ping")

    def test_two_frames_arrive_together(self):
        f1 = fc.encode_frame(TYPE_JSON, fc.encode_json({"n": 1}))
        f2 = fc.encode_frame(TYPE_JSON, fc.encode_json({"n": 2}))
        self.a.sendall(f1 + f2)
        got = [fc.decode_json(fc.read_frame(self.b, 1000, 2)[1])["n"] for _ in range(2)]
        self.assertEqual(got, [1, 2])

    def test_big_audio_frame_and_header(self):
        wav = bytes(range(256)) * 400          # about 100 KB
        payload = fc.encode_audio(7, 3, wav)
        t = threading.Thread(target=lambda: fc.write_frame(self.a, TYPE_AUDIO, payload))
        t.start()
        ftype, got = fc.read_frame(self.b, 1024 * 1024, 2)
        t.join()
        self.assertEqual(ftype, TYPE_AUDIO)
        self.assertEqual(fc.decode_audio(got), (7, 3, wav))

    def test_hebrew_text_survives(self):
        fc.write_frame(self.a, TYPE_JSON, fc.encode_json({"name": "שלום"}))
        self.assertEqual(fc.decode_json(fc.read_frame(self.b, 1000, 2)[1])["name"], "שלום")

    # T2: invalid frames
    def test_length_above_max_is_rejected_without_reading_body(self):
        self.a.sendall((MAX_FRAME_TO_SERVER + 1).to_bytes(4, "big"))   # no body follows
        with self.assertRaises(fc.FrameError):
            fc.read_frame(self.b, MAX_FRAME_TO_SERVER, 2)

    def test_zero_length_is_rejected(self):
        self.a.sendall((0).to_bytes(4, "big"))
        with self.assertRaises(fc.FrameError):
            fc.read_frame(self.b, 100, 2)

    def test_unknown_type_is_rejected(self):
        self.a.sendall(fc.encode_frame(9, b"x"))
        with self.assertRaises(fc.FrameError):
            fc.read_frame(self.b, 100, 2)

    def test_connection_closed_in_the_middle(self):
        self.a.sendall((50).to_bytes(4, "big") + b"\x01abc")
        self.a.close()
        with self.assertRaises(fc.ConnectionClosed):
            fc.read_frame(self.b, 100, 2)

    def test_closed_before_any_byte(self):
        self.a.close()
        with self.assertRaises(fc.ConnectionClosed):
            fc.read_frame(self.b, 100, 2)

    def test_idle_timeout(self):
        with self.assertRaises(fc.FrameTimeout):
            fc.read_frame(self.b, 100, idle_timeout=0.2)

    def test_slow_trickle_hits_total_frame_deadline(self):
        stop = threading.Event()

        def trickle():
            self.a.sendall((100).to_bytes(4, "big"))
            while not stop.is_set():
                try:
                    self.a.sendall(b"\x01")
                except OSError:
                    return
                time.sleep(0.1)       # each recv succeeds, but the whole frame never completes
        threading.Thread(target=trickle, daemon=True).start()
        t0 = time.monotonic()
        with self.assertRaises(fc.FrameTimeout):
            fc.read_frame(self.b, 1000, idle_timeout=2, frame_timeout=0.5)
        stop.set()
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_bad_json_variants(self):
        for bad in (b"\xff\xfe", b"{not json", b"[1,2]", b"null", b"[" * 100000):
            with self.assertRaises(fc.FrameError):
                fc.decode_json(bad)

    def test_audio_payload_too_short(self):
        with self.assertRaises(fc.FrameError):
            fc.decode_audio(b"\x00" * 8)


if __name__ == "__main__":
    unittest.main()
