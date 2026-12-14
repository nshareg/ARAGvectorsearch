"""Send index and search commands to the Java worker over binary pipes."""

import os
from pathlib import Path
import queue
import struct
import subprocess
import threading
import time

from scripts.build import BUILD, java_tool

# Command IDs are shared with EngineWorker.java.
CREATE = 1
ADD = 2
INFO = 3
SEARCH = 4

MODES = {"NONE": 0, "POST": 1, "PRE": 2, "TRAVERSAL": 3}
COUNTERS = ("distances", "expanded_nodes", "examined_edges", "predicate_checks",
            "queue_operations", "base_distances", "upper_distances")
READ_TIMEOUT = 300


class EngineError(RuntimeError):
    """java execution or transport failed; the worker is no longer usable."""


class _PipeReader:
    """read binary subprocess pipes on Windows and POSIX with bounded buffering."""

    def __init__(self, stream):
        self.stream = stream
        self.chunks = queue.Queue(maxsize=16)
        self.pending = bytearray()
        self.offset = 0
        self.finished = threading.Event()
        self.failure = None
        self.thread = threading.Thread(target=self._pump, name="java-output", daemon=True)
        self.thread.start()

    def _publish(self, chunk):
        while not self.finished.is_set():
            try:
                self.chunks.put(chunk, timeout=0.1)
                return
            except queue.Full:
                continue

    def _pump(self):
        try:
            while not self.finished.is_set():
                chunk = self.stream.read(65536)
                self._publish(chunk)
                if not chunk:
                    return
        except (OSError, ValueError) as error:
            self._publish(error)

    def read(self, length, timeout):
        deadline = time.monotonic() + timeout
        if len(self.pending) - self.offset < length and self.offset:
            del self.pending[:self.offset]
            self.offset = 0
        while len(self.pending) - self.offset < length:
            if self.failure is not None:
                raise self.failure
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Pipe read timed out")
            try:
                chunk = self.chunks.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError("Pipe read timed out") from None
            if isinstance(chunk, Exception):
                self.failure = chunk
            elif not chunk:
                self.failure = EOFError("Worker output closed")
            else:
                self.pending.extend(chunk)
        end = self.offset + length
        result = bytes(self.pending[self.offset:end])
        self.offset = end
        if self.offset == len(self.pending):
            self.pending.clear()
            self.offset = 0
        return result

    def stop(self):
        self.finished.set()


class JavaWorker:
    def __init__(self, dataset, config, diagnostics_directory):
        self.dimensions = dataset["dimensions"]
        self.count = dataset["count"]
        self.closed = False
        self.lock = threading.RLock()
        log_path = Path(diagnostics_directory) / "java-worker.log"
        self.stderr = log_path.open("ab")
        classpath = os.pathsep.join(str(BUILD / name) for name in ("engine.jar", "app.jar"))
        command = [java_tool("java"), "--add-modules=jdk.incubator.vector", "-Xmx2g",
                   "-cp", classpath, "local.vectorapp.EngineWorker"]
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.stderr, bufsize=0)
            self.reader = _PipeReader(self.process.stdout)
            payload = struct.pack(">iiiiiq?", CREATE, self.count, self.dimensions, config["m"],
                                  config["ef_construction"], config["seed"],
                                  config["backend"] == "VECTOR")
            self._send(payload)
        except BaseException:
            self.close()
            raise

    def _read(self, length):
        try:
            return self.reader.read(length, READ_TIMEOUT)
        except TimeoutError:
            self.abort()
            raise EngineError("Java worker timed out. See java-worker.log.") from None
        except EOFError:
            raise EngineError("Java worker stopped. See java-worker.log (memory or engine error).") from None
        except (OSError, ValueError) as error:
            raise EngineError(f"Java transport failed: {error}") from error

    def _unpack(self, format_name):
        return struct.unpack(format_name, self._read(struct.calcsize(format_name)))

    def _string(self):
        length, = self._unpack(">i")
        if not 0 <= length <= 1048576:
            raise EngineError("Invalid response length from Java.")
        return self._read(length).decode("utf-8")

    def _send(self, payload):
        if self.closed:
            raise EngineError("Index is closed.")
        try:
            view = memoryview(payload)
            while view:
                written = self.process.stdin.write(view)
                if not written:
                    raise BrokenPipeError("Worker input closed")
                view = view[written:]
            status, = self._unpack(">i")
            if status:
                raise EngineError(self._string())
        except (OSError, ValueError) as error:
            raise EngineError(f"Java transport failed: {error}") from error

    def add(self, batch):
        with self.lock:
            self._send(struct.pack(">ii", ADD, len(batch)) + b"".join(row["vector"] for row in batch))
            count, = self._unpack(">i")
            return count

    def info(self):
        with self.lock:
            self._send(struct.pack(">i", INFO))
            values = self._unpack(">iiiqqqq")
            keys = ("count", "max_level", "entry_point", "graph_estimated_bytes",
                    "vector_payload_bytes", "metadata_payload_bytes", "workspace_estimated_bytes")
            return dict(zip(keys, values), construction_checksum=self._string())

    def search(self, blob, parameters, mask):
        with self.lock:
            header = struct.pack(
                ">iiiiii?", SEARCH, MODES[parameters["mode"]], parameters["k"],
                parameters["ef_search"], parameters["post_candidates"],
                parameters["max_base_distances"], parameters["instrumentation"],
            )
            self._send(header + blob + struct.pack(">i", len(mask)) + mask)
            return self._read_search_result()

    def _read_search_result(self):
        elapsed_ns, = self._unpack(">q")
        algorithm = self._string()
        count, = self._unpack(">i")
        neighbors = [self._unpack(">if") for _ in range(count)]
        instrumented, = self._unpack(">?")
        counters = dict(zip(COUNTERS, self._unpack(">7q"))) if instrumented else None
        has_traversal, = self._unpack(">?")
        traversal = None
        if has_traversal:
            policy = self._string()
            termination_reason = self._string()
            exhausted, distances = self._unpack(">?i")
            traversal = dict(policy=policy, termination_reason=termination_reason,
                             budget_exhausted=exhausted, base_distances=distances)
        workspace, = self._unpack(">q")
        return dict(engine_ms=elapsed_ns / 1e6, executed_algorithm=algorithm,
                    neighbors=neighbors, counters=counters, traversal=traversal,
                    workspace_estimated_bytes=workspace)

    def close(self):
        with self.lock:
            if self.closed:
                return
            process = getattr(self, "process", None)
            reader = getattr(self, "reader", None)
            if reader is not None:
                reader.stop()
            if process is not None:
                try:
                    if process.poll() is None:
                        process.stdin.close()
                        process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    process.wait()
                finally:
                    if reader is not None:
                        reader.thread.join(timeout=5)
                    for pipe in (process.stdin, process.stdout):
                        if pipe and not pipe.closed:
                            pipe.close()
            self.stderr.close()
            self.closed = True

    def abort(self):
        """interrupt a blocked operation so its owning caller can perform normal cleanup."""
        process = getattr(self, "process", None)
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
