"""dataset selection, local-file ingestion, construction settings, and preview."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app.ui.common import inspect_record, short_json, table
from app.validation import ValidationError
from scripts.build import ROOT


class DatasetTab(ttk.Frame):
    def __init__(self, parent, owner):
        super().__init__(parent, padding=10)
        self.owner = owner
        self.selected_id = None
        self.dataset_signature = None
        self.offset = 0
        self.preview_records = {}
        self.datasets = []
        self.append_ids = {"New dataset": None}
        self.path = tk.StringVar()
        self.name = tk.StringVar()
        self.append_to = tk.StringVar(value="New dataset")
        self.page_label = tk.StringVar(value="No dataset selected")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self.create_import()
        self.create_library()
        self.create_preview()

    def create_import(self):
        frame = ttk.LabelFrame(self, text="Import vectors and metadata", padding=10)
        frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="File:").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.path).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(frame, text="Browse…", command=self.choose_file).grid(row=0, column=2)
        ttk.Label(frame, text="Dataset name:").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(frame, textvariable=self.name).grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Label(frame, text="Add to:").grid(row=2, column=0, sticky="w")
        self.append_box = ttk.Combobox(frame, textvariable=self.append_to, state="readonly")
        self.append_box.grid(row=2, column=1, sticky="ew", padx=8)
        self.append_box.configure(values=("New dataset",))
        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.owner.action_button(buttons, "Import file", self.import_file).pack(side="left")
        self.owner.action_button(buttons, "Load example", self.import_example).pack(side="left", padx=8)
        self.owner.action_button(buttons, "Load local arXiv", self.import_arxiv).pack(side="left")
        ttk.Label(buttons, text="JSONL / CSV / JSON / FBIN. Adding records creates a new dataset.") \
            .pack(side="left", padx=8)

    def create_library(self):
        frame = ttk.Frame(self)
        frame.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        frame.columnconfigure(0, weight=1)
        library = ttk.LabelFrame(frame, text="Saved datasets", padding=8)
        library.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        table_frame, self.library = table(library, [("name", "Name"), ("count", "Vectors"),
                                                    ("dimensions", "Dimensions")], height=5)
        table_frame.pack(fill="both", expand=True)
        self.library.bind("<<TreeviewSelect>>", self.select_dataset)
        toolbar = ttk.Frame(library)
        toolbar.pack(fill="x", pady=(6, 0))
        self.owner.action_button(toolbar, "Delete dataset", self.delete_dataset).pack(side="left")
        ttk.Label(toolbar, text="Select a record below; double-click to inspect.").pack(side="left", padx=10)
        construction = ttk.LabelFrame(frame, text="Construction settings (require rebuild)", padding=8)
        construction.grid(row=0, column=1, sticky="nsew")
        self.defaults = {"m": "16", "ef_construction": "200", "seed": "42", "backend": "VECTOR"}
        self.config = {key: tk.StringVar(value=value) for key, value in self.defaults.items()}
        labels = {"m": "M", "ef_construction": "efConstruction", "seed": "Seed",
                  "backend": "Query backend"}
        for row, (key, label) in enumerate(labels.items()):
            ttk.Label(construction, text=label).grid(row=row, column=0, sticky="w", pady=2)
            if key == "backend":
                control = ttk.Combobox(construction, textvariable=self.config[key],
                                       values=("SCALAR", "VECTOR"), state="readonly", width=14)
            else:
                control = ttk.Entry(construction, textvariable=self.config[key], width=16)
            control.grid(row=row, column=1, padx=(10, 0), pady=2)
        self.owner.action_button(construction, "Build / replace HNSW index", self.build_index) \
            .grid(row=len(labels), column=0, columnspan=2, pady=(8, 0), sticky="ew")
        self.stop_index_button = self.owner.index_stop_button(construction)
        self.stop_index_button.grid(row=len(labels) + 1, column=0, columnspan=2, pady=(4, 0), sticky="ew")

    def create_preview(self):
        frame = ttk.LabelFrame(self, text="Record preview", padding=8)
        frame.grid(row=2, column=0, sticky="nsew")
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 6))
        ttk.Button(toolbar, text="Previous", command=lambda: self.change_page(-25)).pack(side="left")
        ttk.Button(toolbar, text="Next", command=lambda: self.change_page(25)).pack(side="left", padx=6)
        ttk.Label(toolbar, textvariable=self.page_label).pack(side="left", padx=10)
        table_frame, self.preview = table(frame, [("id", "ID"), ("vector", "Vector"),
                                                 ("metadata", "Metadata"), ("description", "Description")])
        table_frame.pack(fill="both", expand=True)
        self.preview.column("metadata", width=400)
        self.preview.bind("<Double-1>", self.inspect_preview)
        self.preview.bind("<Return>", self.inspect_preview)

    def choose_file(self):
        path = filedialog.askopenfilename(parent=self.owner.root, title="Import vector dataset",
                                         filetypes=[("Vector datasets", "*.jsonl *.json *.csv *.fbin"),
                                                    ("Float32 binary embeddings", "*.fbin"),
                                                    ("All files", "*")])
        if path:
            self.path.set(path)
            if not self.name.get():
                self.name.set(Path(path).stem)

    def import_file(self):
        path = Path(self.path.get()).expanduser()
        if not path.is_file():
            raise ValidationError("Choose an existing JSONL, JSON, CSV, or FBIN file.")
        format_name = path.suffix.lstrip(".").lower()
        if format_name not in ("jsonl", "json", "csv", "fbin"):
            raise ValidationError("Supported formats are JSONL, JSON, CSV, and FBIN.")
        name = self.name.get().strip() or path.stem
        parent = self.append_ids.get(self.append_to.get())
        self.owner.perform("Starting import", lambda: self.owner.application.import_dataset(
            path, format_name, name, parent, remove_source=False))

    def import_example(self):
        self.owner.perform("Loading example", lambda: self.owner.application.import_dataset(
            ROOT / "examples/catalog.jsonl", "jsonl", "Example document catalog", remove_source=False))

    def import_arxiv(self):
        path = self.owner.application.store.directory / "next-stage/arxiv-100k.fbin"
        if not path.is_file():
            selected = filedialog.askopenfilename(
                parent=self.owner.root, title="Choose arXiv embeddings",
                filetypes=[("Float32 binary embeddings", "*.fbin")])
            if not selected:
                return
            path = Path(selected)
        self.path.set(str(path))
        self.name.set("arXiv 100K embeddings")
        self.append_to.set("New dataset")
        self.import_file()

    def update_state(self, snapshot):
        self.datasets = snapshot["datasets"]
        signature = [(item["id"], item["config"]) for item in self.datasets]
        if signature == self.dataset_signature:
            return
        self.dataset_signature = signature
        self.append_ids = {"New dataset": None}
        for item in self.datasets:
            self.append_ids[f"{item['name']} [{item['id'][:8]}]"] = item["id"]
        self.append_box.configure(values=list(self.append_ids))
        if self.append_to.get() not in self.append_ids:
            self.append_to.set("New dataset")
        self.library.delete(*self.library.get_children())
        for item in self.datasets:
            self.library.insert("", "end", iid=item["id"], values=(
                item["name"], item["count"], item["dimensions"]))
        if self.selected_id not in {item["id"] for item in self.datasets}:
            self.selected_id = None
        identifier = self.selected_id or (self.datasets[0]["id"] if self.datasets else None)
        if identifier:
            self.library.selection_set(identifier)
            self.library.focus(identifier)
        else:
            self.preview.delete(*self.preview.get_children())
            self.page_label.set("No dataset selected")

    def select_dataset(self, _event=None):
        selection = self.library.selection()
        if not selection:
            return
        identifier = selection[0]
        changed = self.selected_id != identifier
        self.selected_id = identifier
        dataset = self.selected_dataset()
        if changed:
            self.offset = 0
            config = dataset["config"] or self.defaults
            for key, variable in self.config.items():
                variable.set(str(config[key]))
            self.load_preview()

    def selected_dataset(self):
        return next((item for item in self.datasets if item["id"] == self.selected_id), None)

    def change_page(self, delta):
        dataset = self.selected_dataset()
        if dataset and 0 <= self.offset + delta < dataset["count"]:
            self.offset += delta
            self.load_preview()

    def load_preview(self):
        identifier = self.selected_id
        offset = self.offset
        self.owner.background(lambda: self.owner.application.store.preview(identifier, offset),
                              lambda records: self.show_preview(identifier, offset, records))

    def show_preview(self, identifier, offset, records):
        if identifier != self.selected_id or offset != self.offset:
            return
        self.preview.delete(*self.preview.get_children())
        self.preview_records = {str(record["row_id"]): record for record in records}
        for key, record in self.preview_records.items():
            self.preview.insert("", "end", iid=key, values=(record["id"],
                short_json(record["vector"], 100), short_json(record["metadata"]), record["description"]))
        dataset = self.selected_dataset()
        self.page_label.set(f"{offset + 1}–{offset + len(records)} of {dataset['count']} · "
                            f"{dataset['dimensions']} dimensions · "
                            f"{', '.join(dataset['fields']) or 'no metadata fields'}")

    def inspect_preview(self, _event=None):
        selection = self.preview.selection()
        if selection:
            inspect_record(self.owner.root, self.preview_records[selection[0]])

    def build_index(self):
        if not self.selected_id:
            raise ValidationError("Select a saved dataset first.")
        config = {key: variable.get() for key, variable in self.config.items()}
        try:
            for key in ("m", "ef_construction", "seed"):
                config[key] = int(config[key])
        except ValueError as error:
            raise ValidationError("M, efConstruction, and seed must be integers.") from error
        identifier = self.selected_id
        self.owner.perform("Starting index build", lambda: self.owner.application.build_index(identifier, config))

    def delete_dataset(self):
        dataset = self.selected_dataset()
        if not dataset:
            raise ValidationError("Select a dataset first.")
        if messagebox.askyesno("Delete dataset", f"Permanently delete '{dataset['name']}' "
                               "and its saved records?", parent=self.owner.root):
            self.owner.perform("Deleting dataset", lambda: self.owner.application.delete_dataset(dataset["id"]))
