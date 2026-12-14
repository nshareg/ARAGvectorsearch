"""native Python desktop application. Tk owns widgets; workers own slow operations."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
import tkinter as tk
from tkinter import messagebox, ttk

from app.service import Application
from app.ui.datasets import DatasetTab
from app.ui.information import ActivityTab, IndexTab
from app.ui.search import SearchTab
from scripts.build import ROOT, build

POLL_INTERVAL_MS = 200
APP_NAME = "Aragvectorsearch"


class DesktopApp:
    def __init__(self, root, application):
        self.root = root
        self.application = application
        self.executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="vector-ui")
        self.completions = queue.Queue()
        self.snapshot = dict(datasets=[], active=None, job=None)
        self.buttons = []
        self.stop_buttons = []
        self.operation_busy = False
        self.refresh_pending = False
        self.closing = False
        self.last_job = None
        self.refresh_ticks = 0
        self.status = tk.StringVar(value="Ready. Import a dataset or load the example.")
        root.title(APP_NAME)
        root.geometry("1200x900")
        root.minsize(1050, 780)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self.callback_error
        self.create_branding()
        self.create_tabs()
        self.root.after(POLL_INTERVAL_MS, self.poll)
        self.request_refresh()

    def create_branding(self):
        source = tk.PhotoImage(master=self.root, file=str(ROOT / "assets/logo.png"))
        longest_side = max(source.width(), source.height())
        self.app_icon = source.subsample(max(1, (longest_side + 255) // 256))
        self.header_logo = source.subsample(max(1, (longest_side + 39) // 40))
        self.root.iconphoto(True, self.app_icon)
        header = ttk.Frame(self.root, padding=(12, 8, 12, 0))
        header.pack(fill="x")
        ttk.Label(header, image=self.header_logo).pack(side="left")
        ttk.Label(header, text=APP_NAME).pack(side="left", padx=10)

    def create_tabs(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)
        self.datasets = DatasetTab(self.notebook, self)
        self.search = SearchTab(self.notebook, self)
        self.index = IndexTab(self.notebook, self)
        self.activity = ActivityTab(self.notebook, self)
        for title, tab in (("Datasets", self.datasets), ("Search", self.search),
                           ("Index information", self.index), ("Activity / logs", self.activity)):
            self.notebook.add(tab, text=title)
        self.notebook.bind("<<NotebookTabChanged>>", self.tab_changed)
        footer = ttk.Frame(self.root, padding=(10, 3, 10, 10))
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.status, wraplength=950).pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(footer, length=180, mode="indeterminate")
        self.progress.pack(side="right", padx=(10, 0))

    def action_button(self, parent, title, command, requires_index=False, allow_during_job=False):
        button = ttk.Button(parent, text=title, command=lambda: self.guard(command))
        self.buttons.append((button, requires_index, allow_during_job))
        return button

    def index_stop_button(self, parent):
        button = ttk.Button(parent, text="Stop indexing", state="disabled",
                            command=lambda: self.guard(self.stop_indexing))
        self.stop_buttons.append(button)
        return button

    def stop_indexing(self):
        if self.application.stop_index_build():
            self.status.set("Stopping index build…")
            for button in self.stop_buttons:
                button.configure(state="disabled")
        self.request_refresh()

    def guard(self, operation):
        if self.closing:
            return
        try:
            operation()
        except Exception as error:
            self.show_error(error)

    def callback_error(self, exception_type, error, traceback):
        self.show_error(error)

    def show_error(self, error):
        self.application.activity.record("desktop_error", level="error", error=str(error),
                                         error_type=type(error).__name__)
        self.status.set(str(error))
        messagebox.showerror("Vector Search", str(error), parent=self.root)

    def background(self, operation, callback=None, foreground=False):
        if self.closing:
            return
        future = self.executor.submit(operation)
        future.add_done_callback(lambda completed: self.completions.put((completed, callback, foreground)))

    def perform(self, label, operation, callback=None):
        if self.operation_busy:
            raise ValueError("Wait for the current operation to finish.")
        self.operation_busy = True
        self.status.set(label + "…")
        self.update_buttons()
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        self.background(operation, callback, foreground=True)

    def request_refresh(self):
        if self.refresh_pending or self.closing:
            return
        self.refresh_pending = True
        self.background(self.application.state, self.receive_snapshot)

    def receive_snapshot(self, snapshot):
        self.refresh_pending = False
        self.snapshot = snapshot
        self.datasets.update_state(snapshot)
        self.search.update_state(snapshot)
        self.index.update_state(snapshot)
        self.update_buttons()
        self.update_job(snapshot["job"])

    def update_buttons(self):
        job_running = self.snapshot["job"] and self.snapshot["job"]["status"] == "running"
        for button, needs_index, allow_job in self.buttons:
            disabled = self.operation_busy or (job_running and not allow_job)
            disabled = disabled or (needs_index and self.snapshot["active"] is None)
            button.configure(state="disabled" if disabled else "normal")
        job = self.snapshot["job"]
        can_stop = job and job["kind"] == "build" and job["status"] == "running" and job["can_stop"]
        for button in self.stop_buttons:
            button.configure(state="normal" if can_stop else "disabled")

    def update_job(self, job):
        if job and job["status"] == "running":
            if job["stop_requested"]:
                self.status.set("Stopping index build…")
                return
            self.status.set(f"{job['kind'].capitalize()}: {job['message']} · "
                            f"{job['completed']}" + (f" / {job['total']} records" if job["total"] else " records"))
            if job["total"]:
                self.progress.stop()
                self.progress.configure(mode="determinate", maximum=job["total"], value=job["completed"])
            elif not self.operation_busy:
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
            return
        if not self.operation_busy:
            self.progress.stop()
            self.progress.configure(value=0)
        if not job:
            return
        key = (job["id"], job["status"])
        if key == self.last_job:
            return
        self.last_job = key
        if job["status"] == "failed":
            self.show_error(RuntimeError(job["message"]))
        elif job["status"] == "cancelled":
            self.status.set("Index build stopped. Saved datasets and any previous index are available.")
            self.activity.refresh()
        else:
            self.status.set(f"{job['kind'].capitalize()} complete.")
            if job["kind"] == "import":
                identifier = job["result"]["dataset_id"]
                if self.datasets.library.exists(identifier):
                    self.datasets.library.selection_set(identifier)
                    self.datasets.library.focus(identifier)
            self.activity.refresh()

    def poll(self):
        if self.closing:
            return
        self.drain_completions()
        self.refresh_ticks += 1
        if self.refresh_ticks % 4 == 0:
            self.request_refresh()
        self.root.after(POLL_INTERVAL_MS, self.poll)

    def drain_completions(self):
        while True:
            try:
                future, callback, foreground = self.completions.get_nowait()
            except queue.Empty:
                return
            if foreground:
                self.operation_busy = False
            try:
                result = future.result()
                if callback:
                    callback(result)
                if foreground:
                    self.status.set("Operation complete.")
            except Exception as error:
                self.refresh_pending = False
                self.show_error(error)
            if foreground:
                self.request_refresh()
                self.update_buttons()

    def tab_changed(self, _event=None):
        if str(self.notebook.select()) == str(self.activity):
            self.activity.refresh()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.status.set("Closing Java resources…")
        self.root.withdraw()
        try:
            self.application.close()
        finally:
            self.executor.shutdown(wait=True, cancel_futures=True)
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=f"{APP_NAME}: native HNSW vector search application")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    arguments = parser.parse_args()
    build()
    root = tk.Tk()
    application = Application(arguments.data_dir)
    desktop = DesktopApp(root, application)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        desktop.close()


if __name__ == "__main__":
    main()
