"""persistent immutable datasets, streamed ingestion, and bounded record previews."""
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid

from app.fbin import read_fbin
from app.validation import ValidationError, index_config, parse_json, record_values, unpack_vector

BATCH_SIZE = 512


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class DatasetStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "datasets.sqlite3"
        with self.connection() as connection:
            connection.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS datasets (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, count INTEGER NOT NULL,
                    dimensions INTEGER NOT NULL, created_at TEXT NOT NULL, fields TEXT NOT NULL,
                    config TEXT
                );
                CREATE TABLE IF NOT EXISTS records (
                    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                    row_id INTEGER NOT NULL, external_id TEXT NOT NULL, vector BLOB NOT NULL,
                    metadata TEXT NOT NULL, description TEXT NOT NULL,
                    PRIMARY KEY (dataset_id, row_id), UNIQUE(dataset_id, external_id)
                );
            """)

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def dataset(row):
        result = dict(row)
        result["fields"] = json.loads(result["fields"])
        result["config"] = index_config(json.loads(result["config"])) if result["config"] else None
        return result

    def list(self):
        with self.connection() as connection:
            return [self.dataset(row) for row in connection.execute(
                "SELECT * FROM datasets ORDER BY created_at DESC")]

    def get(self, identifier):
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM datasets WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise ValidationError("Dataset does not exist.")
            return self.dataset(row)

    def import_file(self, path, format_name, name, progress, append_to=None):
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValidationError("Dataset name must contain 1–200 characters.")
        parent = self.get(append_to) if append_to else None
        identifier = uuid.uuid4().hex
        count = parent["count"] if parent else 0
        dimensions = parent["dimensions"] if parent else None
        fields = parent["fields"] if parent else {}
        with self.connection() as connection:
            connection.execute("INSERT INTO datasets VALUES (?,?,?,?,?,?,NULL)",
                               (identifier, name.strip(), count, dimensions or 0, timestamp(), "{}"))
            if parent:
                connection.execute("INSERT INTO records SELECT ?, row_id, external_id, vector, "
                                   "metadata, description FROM records WHERE dataset_id=?",
                                   (identifier, parent["id"]))
            inserted = 0
            for row_number, record in enumerate(read_records(path, format_name), 1):
                try:
                    values = record_values(record, dimensions)
                    dimensions = len(values[1]) // 4
                    connection.execute("INSERT INTO records VALUES (?,?,?,?,?,?)",
                                       (identifier, count, *values))
                    update_fields(fields, json.loads(values[2]))
                except (ValidationError, sqlite3.IntegrityError) as error:
                    detail = "Duplicate vector ID." if isinstance(error, sqlite3.IntegrityError) else str(error)
                    raise ValidationError(f"Record {row_number}: {detail}") from error
                count += 1
                inserted += 1
                if inserted % BATCH_SIZE == 0:
                    progress(inserted, None, "Validating and saving records")
            if inserted == 0:
                raise ValidationError("The uploaded dataset contains no records.")
            connection.execute("UPDATE datasets SET count=?, dimensions=?, fields=? WHERE id=?",
                               (count, dimensions, json.dumps(fields), identifier))
        return self.get(identifier)

    def batches(self, identifier):
        with self.connection() as connection:
            cursor = connection.execute("SELECT row_id, vector FROM records WHERE dataset_id=? "
                                        "ORDER BY row_id", (identifier,))
            while True:
                batch = cursor.fetchmany(BATCH_SIZE)
                if not batch:
                    break
                yield batch

    def metadata_rows(self, identifier):
        with self.connection() as connection:
            cursor = connection.execute("SELECT row_id, metadata FROM records WHERE dataset_id=? "
                                        "ORDER BY row_id", (identifier,))
            for row in cursor:
                yield row["row_id"], json.loads(row["metadata"])

    def preview(self, identifier, offset=0, limit=25):
        self.get(identifier)
        with self.connection() as connection:
            rows = connection.execute("SELECT * FROM records WHERE dataset_id=? ORDER BY row_id "
                                      "LIMIT ? OFFSET ?", (identifier, limit, offset))
            return [self.record(row, vector=True) for row in rows]

    @staticmethod
    def record(row, vector=False):
        result = {"row_id": row["row_id"], "id": row["external_id"],
                  "metadata": json.loads(row["metadata"]), "description": row["description"]}
        if vector:
            result["vector"] = unpack_vector(row["vector"])
        return result

    def get_record(self, identifier, external_id=None, row_id=None):
        column = "external_id" if external_id is not None else "row_id"
        value = str(external_id) if external_id is not None else row_id
        with self.connection() as connection:
            row = connection.execute(f"SELECT * FROM records WHERE dataset_id=? AND {column}=?",
                                     (identifier, value)).fetchone()
            if row is None:
                raise ValidationError("Vector ID does not exist in this dataset.")
            return self.record(row, vector=external_id is not None)

    def save_config(self, identifier, config):
        with self.connection() as connection:
            connection.execute("UPDATE datasets SET config=? WHERE id=?",
                               (json.dumps(config), identifier))

    def delete(self, identifier):
        self.get(identifier)
        with self.connection() as connection:
            connection.execute("DELETE FROM datasets WHERE id=?", (identifier,))


def update_fields(fields, metadata):
    for key, value in metadata.items():
        if key not in fields and len(fields) >= 128:
            raise ValidationError("Dataset supports at most 128 distinct metadata fields.")
        entry = fields.setdefault(key, {"types": [], "examples": []})
        value_type = "null" if value is None else type(value).__name__
        if value_type not in entry["types"]:
            entry["types"].append(value_type)
        if len(entry["examples"]) < 5 and value not in entry["examples"]:
            entry["examples"].append(value)


def read_records(path, format_name):
    if format_name == "fbin":
        yield from read_fbin(path)
        return
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        if format_name == "jsonl":
            for line_number, line in enumerate(stream, 1):
                if line.strip():
                    try:
                        yield parse_json(line)
                    except ValidationError as error:
                        raise ValidationError(f"Line {line_number}: {error}") from error
        elif format_name == "json":
            records = parse_json(stream.read())
            if not isinstance(records, list):
                raise ValidationError("JSON imports require a top-level array.")
            yield from records
        elif format_name == "csv":
            csv.field_size_limit(16 * 1024 * 1024)
            reader = csv.DictReader(stream)
            if not reader.fieldnames or not {"id", "vector"}.issubset(reader.fieldnames):
                raise ValidationError("CSV must have id and vector columns.")
            for row in reader:
                yield {"id": row["id"], "vector": parse_json(row["vector"]),
                       "metadata": parse_json(row.get("metadata") or "{}"),
                       "description": row.get("description") or ""}
        else:
            raise ValidationError("Supported formats: .jsonl, .json, .csv, .fbin")
