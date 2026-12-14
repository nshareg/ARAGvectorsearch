"""concise structured application activity with persistent JSONL export."""
from collections import deque
import json
from pathlib import Path
import threading

from app.datasets import timestamp


class ActivityLog:
    def __init__(self, directory):
        self.path = Path(directory) / "activity.jsonl"
        self.lock = threading.Lock()
        self.events = deque(maxlen=200)
        if self.path.exists():
            with self.path.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        self.events.append(json.loads(line))
                    except ValueError:
                        continue  # A crash may leave one incomplete trailing line.

    def record(self, event, level="info", **details):
        entry = dict(timestamp=timestamp(), event=event, level=level)
        entry.update(details)
        with self.lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")
            self.events.append(entry)
        return entry

    def recent(self):
        with self.lock:
            return list(reversed(self.events))

    def clear(self):
        """clear saved and displayed history while serializing with log writers/exports."""
        with self.lock:
            self.path.write_text("", encoding="utf-8")
            self.events.clear()
