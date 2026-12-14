"""simple index information and application activity panels."""
import json
from pathlib import Path
import shutil
import tkinter as tk
from tkinter import ttk

from app.ui.common import save_path, set_text, table, text_panel
from scripts.build import ROOT


class IndexTab(ttk.Frame):
    def __init__(self, parent, owner):
        super().__init__(parent, padding=10)
        self.owner = owner
        self.active = None
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 10))
        owner.action_button(toolbar, "Rebuild active index", self.rebuild, requires_index=True).pack(side="left")
        owner.action_button(toolbar, "Unload index", self.unload, requires_index=True).pack(side="left", padx=8)
        self.stop_index_button = owner.index_stop_button(toolbar)
        self.stop_index_button.pack(side="left")
        ttk.Label(self, text="Saved records and settings persist. Graphs are reconstructed when built. "
                  "Unloading releases Java resources.", wraplength=1000).pack(anchor="w", pady=(0, 10))
        frame, self.text = text_panel(self)
        frame.pack(fill="both", expand=True)

    def update_state(self, snapshot):
        self.active = snapshot["active"]
        if not self.active:
            set_text(self.text, "No active index. Select a saved dataset and build an HNSW index.")
            return
        information = dict(dataset=self.active["dataset"], config=self.active["config"],
                           built_at=self.active["built_at"], engine=self.active["info"],
                           note="Byte counts are payloads or analytical estimates, not RSS.")
        set_text(self.text, json.dumps(information, indent=2, ensure_ascii=False))

    def rebuild(self):
        active = self.active
        self.owner.perform("Starting rebuild", lambda: self.owner.application.build_index(
            active["dataset"]["id"], active["config"]))

    def unload(self):
        self.owner.perform("Unloading index", self.owner.application.clear_index)


class ActivityTab(ttk.Frame):
    def __init__(self, parent, owner):
        super().__init__(parent, padding=10)
        self.owner = owner
        self.events = {}
        self.last_signature = None
        self.refresh_version = 0
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Button(toolbar, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(toolbar, text="Export logs (JSONL)…", command=lambda: owner.guard(self.export)).pack(
            side="left", padx=8)
        self.clear_button = owner.action_button(toolbar, "Clear logs", self.clear_logs,
                                                 allow_during_job=True)
        self.clear_button.pack(side="left", padx=(0, 8))
        ttk.Button(toolbar, text="Java diagnostics…", command=self.diagnostics).pack(side="left")
        frame, self.tree = table(self, [("timestamp", "Timestamp (UTC)"), ("event", "Event"),
                                       ("level", "Level"), ("details", "Details")], height=10)
        frame.pack(fill="both", expand=True)
        self.tree.column("timestamp", width=220)
        self.tree.column("details", width=600)
        self.tree.bind("<<TreeviewSelect>>", self.select)
        detail_frame, self.details = text_panel(self, height=8)
        detail_frame.pack(fill="both", expand=True, pady=(8, 0))

    def refresh(self):
        version = self.refresh_version

        def show_current(events):
            if version == self.refresh_version:
                self.show_events(events)

        self.owner.background(self.owner.application.activity.recent, show_current)

    def clear_logs(self):
        self.owner.perform("Clearing logs", self.owner.application.activity.clear, self.logs_cleared)

    def logs_cleared(self, _result):
        self.refresh_version += 1
        self.show_events([])
        set_text(self.details, "")
        self.refresh()

    def show_events(self, events):
        signature = [(event["timestamp"], event["event"]) for event in events]
        if signature == self.last_signature:
            return
        self.last_signature = signature
        self.tree.delete(*self.tree.get_children())
        self.events = {str(index): event for index, event in enumerate(events)}
        for key, event in self.events.items():
            detail = event.get("error") or event.get("executed_algorithm") or event.get("result", "")
            self.tree.insert("", "end", iid=key, values=(event["timestamp"], event["event"],
                                                          event["level"], str(detail)))

    def select(self, _event=None):
        selection = self.tree.selection()
        if selection and selection[0] in self.events:
            set_text(self.details, json.dumps(self.events[selection[0]], indent=2, ensure_ascii=False))

    def export(self):
        path = save_path(self.owner.root, ".jsonl", "activity.jsonl")
        if path:
            source = self.owner.application.activity.path
            destination = Path(path)
            if source.resolve() == destination.resolve():
                return
            self.owner.perform("Exporting logs", lambda: self.copy_logs(source, destination))

    def copy_logs(self, source, destination):
        with self.owner.application.activity.lock:
            shutil.copyfile(source, destination)

    def diagnostics(self):
        self.owner.background(self.read_diagnostics, self.show_diagnostics)

    def read_diagnostics(self):
        path = self.owner.application.store.directory / "java-worker.log"
        stderr = ""
        if path.exists():
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - 32768))
                stderr = stream.read().decode("utf-8", errors="replace")
        return dict(build=json.loads((ROOT / "build/identity.json").read_text()), java_stderr=stderr)

    def show_diagnostics(self, diagnostics):
        window = tk.Toplevel(self.owner.root)
        window.title("Java runtime diagnostics")
        window.geometry("800x500")
        frame, text = text_panel(window)
        frame.pack(fill="both", expand=True, padx=10, pady=10)
        set_text(text, json.dumps(diagnostics, indent=2))
