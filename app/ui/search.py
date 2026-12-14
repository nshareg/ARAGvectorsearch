"""native query controls, filtering, result inspection, diagnostics, and exports."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from app.ui.common import inspect_record, results_csv, save_path, set_text, short_json, table, text_panel
from app.ui.filters import FilterBuilder
from app.validation import ValidationError, parse_json

MODE_DESCRIPTIONS = {
    "NONE": "Unfiltered HNSW graph search.",
    "POST": "Collect L graph candidates, then filter once. May return fewer than K. K <= L <= efSearch.",
    "PRE": "Prepare eligibility, then search the graph using eligible results. Excluded nodes remain "
           "navigable. Approximate; no exact fallback.",
    "TRAVERSAL": "Check eligibility during graph traversal. Excluded nodes remain navigable. "
                 "The base-distance work limit can stop the search early.",
}


class SearchTab(ttk.Frame):
    def __init__(self, parent, owner):
        super().__init__(parent, padding=10)
        self.owner = owner
        self.active = None
        self.active_key = None
        self.response = None
        self.result_records = {}
        self.dataset_label = tk.StringVar(value="Build an index in Datasets before searching.")
        self.source = tk.StringVar(value="Numeric vector")
        self.query_id = tk.StringVar()
        self.parameters = {key: tk.StringVar(value=value) for key, value in
                           dict(k="10", ef_search="100", post_candidates="100",
                                max_base_distances="10000").items()}
        self.mode = tk.StringVar(value="NONE")
        self.instrumentation = tk.BooleanVar(value=False)
        self.description = tk.StringVar(value=MODE_DESCRIPTIONS["NONE"])
        self.summary = tk.StringVar(value="No search yet.")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(5, weight=1)
        ttk.Label(self, textvariable=self.dataset_label).grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.create_query()
        self.create_parameters()
        self.filters = FilterBuilder(self)
        self.filters.grid(row=3, column=0, sticky="ew", pady=8)
        self.create_actions()
        self.create_results()
        self.render_mode()

    def create_query(self):
        query = ttk.LabelFrame(self, text="Query", padding=8)
        query.grid(row=1, column=0, sticky="ew")
        query.columnconfigure(1, weight=1)
        toolbar = ttk.Frame(query)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        for value in ("Numeric vector", "Dataset vector"):
            ttk.Radiobutton(toolbar, text=value, value=value, variable=self.source,
                             command=self.render_source).pack(side="left", padx=(0, 15))
        ttk.Label(query, text="Vector coordinates:").grid(row=1, column=0, sticky="nw", padx=(0, 8))
        self.vector_input = tk.Text(query, height=3, width=60, wrap="word")
        self.vector_input.grid(row=1, column=1, sticky="ew")
        ttk.Label(query, text="Existing vector ID:").grid(row=2, column=0, sticky="w", pady=6)
        self.id_input = ttk.Entry(query, textvariable=self.query_id)
        self.id_input.grid(row=2, column=1, sticky="ew", pady=6)
        self.query_hint = ttk.Label(query, text="Numeric input: [0.1, 0.2, ...] or comma-separated values.")
        self.query_hint.grid(row=3, column=0, columnspan=2, sticky="w")
        self.render_source()

    def create_parameters(self):
        frame = ttk.LabelFrame(self, text="Search settings (per query)", padding=8)
        frame.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        for column, (key, label) in enumerate((("k", "Top-K"), ("ef_search", "efSearch"),
                                             ("post_candidates", "POST candidates L"),
                                             ("max_base_distances", "TRAVERSAL work limit"))):
            ttk.Label(frame, text=label).grid(row=0, column=column * 2, padx=(0, 6), sticky="w")
            entry = ttk.Entry(frame, textvariable=self.parameters[key], width=9)
            entry.grid(row=0, column=column * 2 + 1, padx=(0, 14))
            setattr(self, key + "_entry", entry)
        ttk.Label(frame, text="Filtering mode:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        mode = ttk.Combobox(frame, textvariable=self.mode, values=list(MODE_DESCRIPTIONS),
                            state="readonly", width=14)
        mode.grid(row=1, column=1, columnspan=2, sticky="w", pady=(8, 0))
        mode.bind("<<ComboboxSelected>>", self.render_mode)
        ttk.Label(frame, textvariable=self.description, wraplength=900).grid(
            row=2, column=0, columnspan=8, sticky="w", pady=(8, 0))

    def create_actions(self):
        frame = ttk.Frame(self)
        frame.grid(row=4, column=0, sticky="ew", pady=8)
        self.search_button = self.owner.action_button(frame, "Search", self.search, requires_index=True,
                                                      allow_during_job=True)
        self.search_button.pack(side="left")
        ttk.Checkbutton(frame, text="Detailed engine counters", variable=self.instrumentation).pack(
            side="left", padx=14)
        ttk.Button(frame, text="Export CSV…", command=lambda: self.owner.guard(self.export_csv)).pack(
            side="right", padx=(8, 0))
        ttk.Button(frame, text="Export JSON…", command=lambda: self.owner.guard(self.export_json)).pack(side="right")

    def create_results(self):
        frame = ttk.LabelFrame(self, text="Results (double-click to inspect)", padding=8)
        frame.grid(row=5, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        ttk.Label(frame, textvariable=self.summary, wraplength=1000).grid(row=0, column=0,
                                                                        sticky="w", pady=(0, 8))
        table_frame, self.results = table(frame, [("rank", "Rank"), ("id", "ID"),
            ("distance", "Squared L2 distance"), ("metadata", "Metadata"),
            ("description", "Description")], height=6)
        table_frame.grid(row=1, column=0, sticky="nsew")
        self.results.column("rank", width=60)
        self.results.column("metadata", width=350)
        self.results.bind("<Double-1>", self.inspect_result)
        self.results.bind("<Return>", self.inspect_result)
        ttk.Button(frame, text="Execution details / counters…", command=self.show_diagnostics).grid(
            row=2, column=0, sticky="w", pady=(6, 0))

    def render_source(self):
        numeric = self.source.get() == "Numeric vector"
        self.vector_input.configure(state="normal" if numeric else "disabled")
        self.id_input.configure(state="disabled" if numeric else "normal")

    def render_mode(self, _event=None):
        mode = self.mode.get()
        self.description.set(MODE_DESCRIPTIONS[mode])
        self.post_candidates_entry.configure(state="normal" if mode == "POST" else "disabled")
        self.max_base_distances_entry.configure(state="normal" if mode == "TRAVERSAL" else "disabled")
        if mode == "NONE":
            self.filters.grid_remove()
        else:
            self.filters.grid()

    def update_state(self, snapshot):
        self.active = snapshot["active"]
        active = self.active
        key = (active["dataset"]["id"], active["built_at"]) if active else None
        if key == self.active_key:
            return
        self.active_key = key
        self.response = None
        self.results.delete(*self.results.get_children())
        self.summary.set("No search yet.")
        if not active:
            self.dataset_label.set("Build an index in Datasets before searching.")
            return
        dataset = active["dataset"]
        self.dataset_label.set(f"Active: {dataset['name']} · {dataset['count']} vectors · "
                               f"{dataset['dimensions']} dimensions · squared L2")
        self.filters.set_fields(dataset["fields"])
        self.vector_input.configure(state="normal")
        self.vector_input.delete("1.0", "end")
        self.render_source()
        self.query_id.set("")
        self.query_hint.configure(text=f"Enter {dataset['dimensions']} numeric coordinates. "
                                  "Dataset-vector queries can return the record itself.")
        self.owner.background(lambda: self.owner.application.store.preview(dataset["id"], limit=1),
                              lambda rows: self.suggest_id(key, rows))

    def suggest_id(self, key, rows):
        if key == self.active_key and rows and not self.query_id.get():
            self.query_id.set(rows[0]["id"])

    def read_request(self):
        if not self.active:
            raise ValidationError("Build an index before searching.")
        mode = self.mode.get()
        try:
            values = {key: int(variable.get()) for key, variable in self.parameters.items()
                      if key in ("k", "ef_search") or (key == "post_candidates" and mode == "POST")
                      or (key == "max_base_distances" and mode == "TRAVERSAL")}
        except ValueError as error:
            raise ValidationError("Search budgets must be integers.") from error
        request = dict(dataset_id=self.active["dataset"]["id"], mode=mode,
                       instrumentation=self.instrumentation.get(), **values)
        if self.source.get() == "Dataset vector":
            request["query_id"] = self.query_id.get()
        else:
            value = self.vector_input.get("1.0", "end").strip()
            request["vector"] = parse_json(value if value.startswith("[") else "[" + value + "]")
        if mode != "NONE":
            request["filter"] = self.filters.expression()
        return request

    def search(self):
        request = self.read_request()
        self.owner.perform("Searching", lambda: self.owner.application.search(request),
                           lambda response: self.show_results(response, request))

    def show_results(self, response, request):
        if request["dataset_id"] != self.active["dataset"]["id"]:
            return
        self.response = response
        self.results.delete(*self.results.get_children())
        self.result_records = {}
        for record in response["results"]:
            key = str(record["row_id"])
            self.result_records[key] = record
            self.results.insert("", "end", iid=key, values=(record["rank"], record["id"],
                f"{record['distance']:.9g}", short_json(record["metadata"]), record["description"]))
        summary = response["summary"]
        self.summary.set(f"{summary['executed_algorithm']} · {summary['returned_count']} / "
                         f"{summary['k']} requested · Java {summary['engine_ms']:.3f} ms · "
                         f"metadata preparation {summary['predicate_ms']:.3f} ms · "
                         f"total {summary['duration_ms']:.2f} ms · eligible: "
                         f"{summary['eligible_count'] if summary['eligible_count'] is not None else 'unfiltered'}")

    def inspect_result(self, _event=None):
        selection = self.results.selection()
        if not selection or not self.response:
            return
        record = self.result_records[selection[0]]
        dataset_id = self.response["summary"]["dataset_id"]
        self.owner.background(lambda: self.owner.application.store.get_record(
            dataset_id, external_id=record["id"]), lambda full: inspect_record(
                self.owner.root, dict(full, distance=record["distance"])))

    def show_diagnostics(self):
        if not self.response:
            return
        window = tk.Toplevel(self.owner.root)
        window.title("Search execution details")
        window.geometry("800x550")
        ttk.Label(window, text="Filtered modes prepare a mask in Python. Java counters measure "
                  "native mask checks, not Python predicate evaluations.", wraplength=740).pack(
                      anchor="w", padx=10, pady=10)
        frame, text = text_panel(window)
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        set_text(text, json.dumps(self.response["summary"], indent=2, ensure_ascii=False))

    def export_csv(self):
        if not self.response:
            raise ValidationError("Run a search before exporting results.")
        path = save_path(self.owner.root, ".csv", "search-results.csv")
        if path:
            Path(path).write_text(results_csv(self.response["results"]), encoding="utf-8", newline="")

    def export_json(self):
        if not self.response:
            raise ValidationError("Run a search before exporting results.")
        path = save_path(self.owner.root, ".json", "search-results.json")
        if path:
            Path(path).write_text(json.dumps(self.response, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
