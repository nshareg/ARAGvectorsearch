"""validation at the application boundary; coordinates are canonical float32."""
import json
import math
import struct

MAX_DIMENSIONS = 65536
MAX_METADATA_FIELDS = 128
# the engine rejects non-finite squared distances. This conservative bound keeps
# squared L2 finite for every pair in the maximum supported dimensionality.
MAX_COORDINATE = 1e16


class ValidationError(ValueError):
    """invalid user input, suitable for display without a traceback."""


def integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValidationError(f"{name} must be an integer from {minimum} to {maximum}.")
    return value


def parse_json(value):
    try:
        return json.loads(value, parse_constant=lambda token: invalid_constant(token))
    except (ValueError, RecursionError) as error:
        raise ValidationError(f"Invalid JSON: {error}") from error


def invalid_constant(token):
    raise ValidationError(f"Non-finite JSON value {token} is not supported.")


def vector_bytes(vector, dimensions=None):
    if not isinstance(vector, list) or not 1 <= len(vector) <= MAX_DIMENSIONS:
        raise ValidationError(f"vector must be a numeric array with 1–{MAX_DIMENSIONS} values.")
    if dimensions is not None and len(vector) != dimensions:
        raise ValidationError(f"Expected {dimensions} dimensions; received {len(vector)}.")
    for coordinate in vector:
        if type(coordinate) not in (int, float):
            raise ValidationError("Vector coordinates must be numbers, not strings or booleans.")
        if not finite_number(coordinate) or abs(coordinate) > MAX_COORDINATE:
            raise ValidationError(f"Coordinates must be finite and within ±{MAX_COORDINATE:g}.")
    return struct.pack(f">{len(vector)}f", *vector)


def unpack_vector(blob):
    return list(struct.unpack(f">{len(blob) // 4}f", blob))


def scalar(value):
    if value is None or type(value) in (str, bool):
        return True
    return type(value) in (int, float) and finite_number(value)


def finite_number(value):
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def metadata_object(value):
    if not isinstance(value, dict) or len(value) > MAX_METADATA_FIELDS:
        raise ValidationError(f"metadata must be an object with at most {MAX_METADATA_FIELDS} fields.")
    for key, item in value.items():
        if not isinstance(key, str) or not key or len(key) > 128 or not scalar(item):
            raise ValidationError("Metadata keys must be nonempty strings; values must be finite scalars.")
    return value


def record_values(record, dimensions=None):
    if not isinstance(record, dict):
        raise ValidationError("Each record must be an object.")
    identifier = record.get("id")
    if type(identifier) not in (str, int) or not str(identifier).strip():
        raise ValidationError("Each record needs a nonempty string or integer id.")
    identifier = str(identifier)
    if len(identifier) > 512:
        raise ValidationError("IDs must be at most 512 characters.")
    blob = vector_bytes(record.get("vector"), dimensions)
    metadata = metadata_object(record.get("metadata", {}))
    description = record.get("description", "")
    if not isinstance(description, str) or len(description) > 16384:
        raise ValidationError("description must be a string of at most 16384 characters.")
    return identifier, blob, json.dumps(metadata, ensure_ascii=False, allow_nan=False), description


def index_config(value):
    if not isinstance(value, dict):
        raise ValidationError("Index configuration must be an object.")
    result = {
        "m": integer(value.get("m", 16), "M", 2, 128),
        "ef_construction": integer(value.get("ef_construction", 200), "efConstruction", 2, 10000),
        "seed": integer(value.get("seed", 42), "seed", -(2 ** 63), 2 ** 63 - 1),
        "backend": value.get("backend", "VECTOR"),
    }
    if result["ef_construction"] < result["m"]:
        raise ValidationError("efConstruction must be at least M.")
    if result["backend"] not in ("SCALAR", "VECTOR"):
        raise ValidationError("backend must be SCALAR or VECTOR.")
    return result
