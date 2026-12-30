"""Constants shared by the client and the server."""

# Frame types
TYPE_JSON = 1
TYPE_AUDIO = 2
KNOWN_TYPES = (TYPE_JSON, TYPE_AUDIO)

# Frame size limits (bytes of the body, not including the 4 length bytes)
MAX_FRAME_TO_SERVER = 16 * 1024
MAX_FRAME_TO_CLIENT = 1024 * 1024

# Time limits (seconds)
FRAME_TIMEOUT = 5.0     # from the first byte of a frame until it is complete
IDLE_TIMEOUT = 60.0     # waiting for the first byte of the next frame
