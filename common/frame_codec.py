"""Sending and receiving whole messages over a socket.

TCP is a stream of bytes with no message boundaries, so every message is sent as a "frame":

    [ 4 bytes: length ] [ 1 byte: type ] [ payload ]
                        \_____ length bytes ______/

The 4 length bytes say how many bytes come after them (the type byte plus the payload).

Type 1 = a JSON message (text).
Type 2 = an audio clip. Its payload starts with 8 bytes:
         4 bytes match_id (0 in practice) + 4 bytes ref_no (question or round number),
         and the rest is the WAV file.
"""
import json
import socket
import time

from common.constants import FRAME_TIMEOUT, KNOWN_TYPES, TYPE_AUDIO, TYPE_JSON

LENGTH_SIZE = 4        # the length field is 4 bytes
AUDIO_HEADER_SIZE = 8  # match_id (4 bytes) + ref_no (4 bytes)


# ---------------------------------------------------------------- errors
class FrameError(Exception):
    """The other side sent an invalid frame. The connection should be closed."""


class ConnectionClosed(Exception):
    """The other side closed the connection."""


class FrameTimeout(Exception):
    """A frame did not arrive in time."""


# ---------------------------------------------------------------- numbers <-> bytes
def number_to_bytes(number, size):
    """Example: number_to_bytes(258, 4) gives b'\\x00\\x00\\x01\\x02'."""
    return number.to_bytes(size, "big")


def bytes_to_number(data):
    """The opposite of number_to_bytes."""
    return int.from_bytes(data, "big")


# ---------------------------------------------------------------- reading
def read_exactly(sock, count, deadline):
    """Read exactly `count` bytes from the socket.

    A single recv() may return fewer bytes than requested, so we repeat until we have all of them.
    `deadline` is the time (time.monotonic) by which we must finish.
    """
    data = b""
    while len(data) < count:
        time_left = deadline - time.monotonic()
        if time_left <= 0:
            raise FrameTimeout("the frame did not arrive in time")
        sock.settimeout(time_left)
        try:
            part = sock.recv(count - len(data))
        except socket.timeout:
            raise FrameTimeout("the frame did not arrive in time")
        except OSError as error:
            raise ConnectionClosed(str(error))
        if part == b"":                     # an empty answer means the other side closed
            raise ConnectionClosed("closed by the other side")
        data += part
    return data


def read_frame(sock, max_length, idle_timeout=None, frame_timeout=FRAME_TIMEOUT):
    """Read one whole frame. Returns (type, payload).

    idle_timeout:  how long to wait for the first byte (None means wait forever).
    frame_timeout: after the first byte arrived, how long we allow for the rest of the frame.
    """
    # Step 1: wait for the first byte of the frame.
    sock.settimeout(idle_timeout)
    try:
        first_byte = sock.recv(1)
    except socket.timeout:
        raise FrameTimeout("no data for a long time")
    except OSError as error:
        raise ConnectionClosed(str(error))
    if first_byte == b"":
        raise ConnectionClosed("closed by the other side")

    # Step 2: the first byte arrived. From now on the whole frame has a time limit.
    deadline = time.monotonic() + frame_timeout
    length_bytes = first_byte + read_exactly(sock, LENGTH_SIZE - 1, deadline)
    length = bytes_to_number(length_bytes)

    # Step 3: check the length BEFORE reading the body.
    if length < 1 or length > max_length:
        raise FrameError("bad frame length: %d" % length)

    # Step 4: read the body (type byte + payload) and check the type.
    body = read_exactly(sock, length, deadline)
    frame_type = body[0]
    payload = body[1:]
    if frame_type not in KNOWN_TYPES:
        raise FrameError("unknown frame type: %d" % frame_type)
    return frame_type, payload


# ---------------------------------------------------------------- writing
def encode_frame(frame_type, payload):
    """Build the bytes of a frame: length + type + payload."""
    body = bytes([frame_type]) + payload
    return number_to_bytes(len(body), LENGTH_SIZE) + body


def write_frame(sock, frame_type, payload):
    try:
        sock.sendall(encode_frame(frame_type, payload))
    except OSError as error:
        raise ConnectionClosed(str(error))


# ---------------------------------------------------------------- JSON messages
def encode_json(message):
    """Python dict -> bytes."""
    return json.dumps(message, ensure_ascii=False).encode("utf-8")


def decode_json(payload):
    """bytes -> Python dict. Anything that is not a valid JSON object is rejected."""
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise FrameError("invalid JSON")
    if not isinstance(message, dict):
        raise FrameError("the JSON is not an object")
    return message


# ---------------------------------------------------------------- audio frames
def encode_audio(match_id, ref_no, wav):
    return number_to_bytes(match_id, 4) + number_to_bytes(ref_no, 4) + wav


def decode_audio(payload):
    """Returns (match_id, ref_no, wav)."""
    if len(payload) <= AUDIO_HEADER_SIZE:
        raise FrameError("audio frame is too short")
    match_id = bytes_to_number(payload[0:4])
    ref_no = bytes_to_number(payload[4:8])
    wav = payload[8:]
    return match_id, ref_no, wav
