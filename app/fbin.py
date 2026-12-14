"""read local little-endian float32 matrices used by the experimental datasets."""
from pathlib import Path
import struct

from app.validation import MAX_DIMENSIONS, ValidationError

HEADER_BYTES = 8
FLOAT_BYTES = 4
MAX_ROWS = 2 ** 31 - 1


def read_fbin(path):
    """stream records without rewriting coordinates or inventing paper metadata."""
    path = Path(path)
    with path.open("rb") as stream:
        header = stream.read(HEADER_BYTES)
        if len(header) != HEADER_BYTES:
            raise ValidationError("FBIN file is missing its 8-byte row-count/dimension header.")
        rows, dimensions = struct.unpack("<II", header)
        if not 1 <= rows <= MAX_ROWS or not 1 <= dimensions <= MAX_DIMENSIONS:
            raise ValidationError("FBIN requires a positive row count and 1–65536 dimensions.")
        row_bytes = dimensions * FLOAT_BYTES
        expected_bytes = HEADER_BYTES + rows * row_bytes
        actual_bytes = path.stat().st_size
        if actual_bytes != expected_bytes:
            raise ValidationError(f"FBIN size mismatch: header expects {expected_bytes} bytes; "
                                  f"file has {actual_bytes}.")
        for index in range(rows):
            payload = stream.read(row_bytes)
            if len(payload) != row_bytes:
                raise ValidationError(f"FBIN row {index} is truncated.")
            yield dict(id=f"{path.stem}:{index}",
                       vector=list(struct.unpack(f"<{dimensions}f", payload)), metadata={})
