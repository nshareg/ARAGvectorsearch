"""application lifecycle, asynchronous jobs, and atomic active-index replacement."""
from dataclasses import dataclass
import threading
import time
import uuid

from app.activity import ActivityLog
from app.bridge import EngineError, JavaWorker, MODES
from app.datasets import DatasetStore, timestamp
from app.filtering import compile_filter
from app.validation import ValidationError, index_config, integer, unpack_vector, vector_bytes


class BuildCancelled(Exception):
    """an index build was stopped before it replaced the active index."""


@dataclass(frozen=True)
class ActiveIndex:
    dataset: dict
    config: dict
    info: dict
    worker: JavaWorker
    built_at: str


class Application:
    def __init__(self, directory):
        self.store = DatasetStore(directory)
        self.activity = ActivityLog(directory)
        self.active_lock = threading.RLock()
        self.state_lock = threading.RLock()
        self.active = None
        self.job = None
        self.job_thread = None
        self.building_worker = None
        self.closing = False
        self.activity.record("application_started")

    def state(self):
        with self.active_lock, self.state_lock:
            active = None
            if self.active:
                active = dict(dataset=self.active.dataset, config=self.active.config,
                              info=self.active.info, built_at=self.active.built_at)
            return dict(datasets=self.store.list(), active=active,
                        job=dict(self.job) if self.job else None)

    def start_job(self, kind, operation):
        with self.state_lock:
            self.require_idle()
            identifier = uuid.uuid4().hex
            self.job = dict(id=identifier, kind=kind, status="running", completed=0,
                            total=None, message="Starting", started_at=timestamp(),
                            can_stop=kind == "build", stop_requested=False)
            self.job_thread = threading.Thread(target=self._run_job,
                                               args=(identifier, operation), daemon=True)
            self.job_thread.start()
            return dict(self.job)

    def require_idle(self):
        if self.closing:
            raise ValidationError("Application is shutting down.")
        if self.job and self.job["status"] == "running":
            raise ValidationError("An import or index build is already running.")

    def progress(self, completed, total, message):
        with self.state_lock:
            if self.job["kind"] == "build":
                self.check_build_stop()
            self.job.update(completed=completed, total=total, message=message)
            if self.closing:
                raise ValidationError("Application is shutting down.")

    def _run_job(self, identifier, operation):
        started = time.perf_counter()
        with self.state_lock:
            kind = self.job["kind"]
        try:
            result = operation()
            with self.state_lock:
                self.job.update(status="complete", message="Complete", result=result, can_stop=False)
            self.activity.record(f"{kind}_completed", job_id=identifier,
                                 duration_ms=round((time.perf_counter() - started) * 1000, 3),
                                 result=result)
        except Exception as error:
            with self.state_lock:
                stopped = kind == "build" and self.job["stop_requested"]
                status = "cancelled" if stopped else "failed"
                message = "Index build stopped." if stopped else str(error)
                self.job.update(status=status, message=message, can_stop=False)
                completed = self.job["completed"]
            self.activity.record(f"{kind}_{status}", level="info" if stopped else "error",
                                 job_id=identifier, message=message, completed=completed,
                                 duration_ms=round((time.perf_counter() - started) * 1000, 3),
                                 **({} if stopped else dict(error=str(error), error_type=type(error).__name__)))

    def check_build_stop(self):
        with self.state_lock:
            if self.closing:
                raise ValidationError("Application is shutting down.")
            if self.job["stop_requested"]:
                raise BuildCancelled("Index build stopped.")

    def stop_index_build(self):
        """stop only a staging build; a published index is never terminated here."""
        with self.state_lock:
            job = self.job
            if not job or job["kind"] != "build" or job["status"] != "running" or not job["can_stop"]:
                return False
            job.update(stop_requested=True, can_stop=False, message="Stopping index build")
            worker = self.building_worker
            self.activity.record("build_stop_requested", job_id=job["id"], completed=job["completed"])
        if worker:
            worker.abort()
        return True

    def import_dataset(self, path, format_name, name, append_to=None, remove_source=True):
        def operation():
            try:
                dataset = self.store.import_file(path, format_name, name, self.progress, append_to)
                return dict(dataset_id=dataset["id"], count=dataset["count"],
                            dimensions=dataset["dimensions"])
            finally:
                if remove_source:
                    path.unlink(missing_ok=True)

        return self.start_job("import", operation)

    def build_index(self, dataset_id, requested_config):
        dataset = self.store.get(dataset_id)
        config = index_config(requested_config or dataset["config"] or {})

        def operation():
            self.check_build_stop()
            worker = JavaWorker(dataset, config, self.store.directory)
            try:
                with self.state_lock:
                    self.building_worker = worker
                    self.check_build_stop()
                self.progress(0, dataset["count"], "Constructing HNSW graph")
                for batch in self.store.batches(dataset_id):
                    self.check_build_stop()
                    count = worker.add(batch)
                    self.progress(count, dataset["count"], "Constructing HNSW graph")
                self.check_build_stop()
                info = worker.info()
                previous = self.publish_index(dataset, config, info, worker)
                worker = None
                if previous:
                    previous.worker.close()
                return dict(dataset_id=dataset_id, count=count,
                            construction_checksum=info["construction_checksum"], config=config)
            finally:
                if worker:
                    worker.close()
                with self.state_lock:
                    self.building_worker = None

        return self.start_job("build", operation)

    def publish_index(self, dataset, config, info, worker):
        with self.active_lock, self.state_lock:
            self.check_build_stop()
            self.store.save_config(dataset["id"], config)
            previous = self.active
            self.active = ActiveIndex(dataset, config, info, worker, timestamp())
            self.building_worker = None
            self.job["can_stop"] = False
            return previous

    def clear_index(self):
        with self.active_lock, self.state_lock:
            self.require_idle()
            if self.active:
                self.active.worker.close()
                self.active = None
                self.activity.record("index_cleared")

    def delete_dataset(self, identifier):
        with self.active_lock, self.state_lock:
            self.require_idle()
            if self.active and self.active.dataset["id"] == identifier:
                self.active.worker.close()
                self.active = None
            self.store.delete(identifier)
            self.activity.record("dataset_deleted", dataset_id=identifier)

    def search(self, request):
        started = time.perf_counter()
        with self.active_lock:
            if self.active is None:
                raise ValidationError("Build an index before searching.")
            active = self.active
            parameters = search_parameters(request)
            if request.get("dataset_id") != active.dataset["id"]:
                raise ValidationError("The active dataset changed. Refresh and try again.")
            if request.get("query_id") is not None:
                record = self.store.get_record(active.dataset["id"], external_id=request["query_id"])
                query = record["vector"]
            else:
                query = request.get("vector")
            blob = vector_bytes(query, active.dataset["dimensions"])
            filter_started = time.perf_counter()
            mask, eligible_count = self.eligibility(active.dataset, request, parameters["mode"])
            predicate_ms = (time.perf_counter() - filter_started) * 1000
            try:
                result = active.worker.search(blob, parameters, mask)
            except EngineError:
                active.worker.close()
                self.active = None
                self.activity.record("index_worker_failed", level="error", dataset_id=active.dataset["id"])
                raise
            neighbors = []
            for rank, (row_id, distance) in enumerate(result.pop("neighbors"), 1):
                record = self.store.get_record(active.dataset["id"], row_id=row_id)
                neighbors.append(dict(rank=rank, distance=distance, **record))
            duration_ms = (time.perf_counter() - started) * 1000
            summary = dict(timestamp=timestamp(), dataset_id=active.dataset["id"],
                           dataset_name=active.dataset["name"], **parameters,
                           index_config=active.config,
                           construction_checksum=active.info["construction_checksum"],
                           filter=request.get("filter") if parameters["mode"] != "NONE" else None,
                           eligible_count=eligible_count, returned_count=len(neighbors),
                           predicate_ms=predicate_ms, duration_ms=duration_ms, **result)
            self.activity.record("search", **summary)
            return dict(results=neighbors, summary=summary,
                        query=dict(id=request.get("query_id"), vector=unpack_vector(blob)))

    def eligibility(self, dataset, request, mode):
        if mode == "NONE":
            return b"", None
        expression = request.get("filter")
        predicate = compile_filter(expression)
        mask = bytearray((dataset["count"] + 7) // 8)
        count = 0
        for row_id, metadata in self.store.metadata_rows(dataset["id"]):
            if predicate(metadata):
                mask[row_id // 8] |= 1 << (row_id % 8)
                count += 1
        return bytes(mask), count

    def close(self):
        with self.state_lock:
            if self.closing:
                return
            self.closing = True
            building_worker = self.building_worker
        if building_worker:
            building_worker.abort()
        if self.active_lock.acquire(blocking=False):
            self.active_lock.release()
        else:
            active = self.active
            if active:
                active.worker.abort()
        if self.job_thread:
            self.job_thread.join(timeout=10)
        with self.active_lock:
            if self.active:
                self.active.worker.close()
                self.active = None
        self.activity.record("application_stopped")


def search_parameters(request):
    mode = request.get("mode", "NONE")
    if mode not in MODES:
        raise ValidationError("Unknown filtering strategy.")
    neighbors = integer(request.get("k", 10), "top-K", 0, 10000)
    search_budget = integer(request.get("ef_search", 100), "efSearch", max(1, neighbors), 1000000)
    post_candidates = integer(request.get("post_candidates", 0), "POST candidates", 0, 1000000)
    work_limit = integer(request.get("max_base_distances", 0), "TRAVERSAL work limit", 0, 1000000000)
    if mode == "POST":
        if not neighbors <= post_candidates <= search_budget:
            raise ValidationError("POST requires top-K ≤ candidates ≤ efSearch.")
    elif post_candidates != 0:
        raise ValidationError("Candidate budget applies only to POST.")
    if mode == "TRAVERSAL":
        if work_limit < 1:
            raise ValidationError("TRAVERSAL requires a positive base-distance work limit.")
    elif work_limit != 0:
        raise ValidationError("Base-distance work limit applies only to TRAVERSAL.")
    instrumentation = request.get("instrumentation", False)
    if type(instrumentation) is not bool:
        raise ValidationError("instrumentation must be true or false.")
    return dict(mode=mode, k=neighbors, ef_search=search_budget, post_candidates=post_candidates,
                max_base_distances=work_limit, instrumentation=instrumentation)
