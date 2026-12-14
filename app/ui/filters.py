"""native scalar metadata filter builder; no raw expression syntax required."""
import csv
import io
import tkinter as tk
from tkinter import ttk

from app.validation import ValidationError, parse_json

OPERATIONS = {
    "equals": "eq", "not equal": "ne", "one of": "in", "between (inclusive)": "range",
    "at least (>=)": "gte", "at most (<=)": "lte", "greater than (>)": "gt",
    "less than (<)": "lt", "exists": "exists",
}
TYPES = ("Text", "Number", "Boolean", "Null")


def typed_value(value, value_type):
    if value_type == "Text":
        return value
    if value_type == "Null":
        return None
    if value_type == "Boolean":
        if value.lower() not in ("true", "false"):
            raise ValidationError("Boolean filter values must be true or false.")
        return value.lower() == "true"
    parsed = parse_json(value)
    if type(parsed) not in (int, float):
        raise ValidationError("Enter a numeric filter value.")
    return parsed


class FilterRow(ttk.Frame):
    def __init__(self, parent, fields, remove):
        super().__init__(parent)
        self.fields = fields
        self.field = tk.StringVar(value=next(iter(fields), ""))
        self.operation = tk.StringVar(value="equals")
        self.value_type = tk.StringVar(value="Text")
        self.value = tk.StringVar()
        self.upper = tk.StringVar()
        self.columnconfigure(3, weight=1)
        self.field_box = ttk.Combobox(self, textvariable=self.field, values=list(fields), width=18)
        self.field_box.grid(row=0, column=0, padx=(0, 5), sticky="ew")
        self.operator_box = ttk.Combobox(self, textvariable=self.operation,
                                        values=list(OPERATIONS), state="readonly", width=19)
        self.operator_box.grid(row=0, column=1, padx=5)
        self.type_box = ttk.Combobox(self, textvariable=self.value_type,
                                    values=TYPES, state="readonly", width=9)
        self.type_box.grid(row=0, column=2, padx=5)
        self.value_frame = ttk.Frame(self)
        self.value_frame.grid(row=0, column=3, padx=5, sticky="ew")
        self.value_frame.columnconfigure(0, weight=1)
        self.value_entry = ttk.Entry(self.value_frame, textvariable=self.value)
        self.value_entry.grid(row=0, column=0, sticky="ew")
        self.boolean_box = ttk.Combobox(self.value_frame, textvariable=self.value,
                                       values=("true", "false"), state="readonly", width=8)
        self.upper_entry = ttk.Entry(self.value_frame, textvariable=self.upper, width=12)
        ttk.Button(self, text="Remove", command=lambda: remove(self)).grid(row=0, column=4, padx=(5, 0))
        self.field_box.bind("<<ComboboxSelected>>", self.infer_type)
        self.operator_box.bind("<<ComboboxSelected>>", self.update_inputs)
        self.type_box.bind("<<ComboboxSelected>>", self.update_inputs)
        self.infer_type()

    def infer_type(self, _event=None):
        information = self.fields.get(self.field.get(), {})
        types = information.get("types", [])
        if "str" in types:
            self.value_type.set("Text")
        elif "bool" in types:
            self.value_type.set("Boolean")
        elif "int" in types or "float" in types:
            self.value_type.set("Number")
        else:
            self.value_type.set("Null")
        examples = information.get("examples", [])
        if examples:
            value = examples[0]
            self.value.set(str(value).lower() if type(value) is bool else str(value))
        self.update_inputs()

    def update_inputs(self, _event=None):
        operator = OPERATIONS[self.operation.get()]
        numeric = operator in ("range", "gt", "gte", "lt", "lte")
        if numeric:
            self.value_type.set("Number")
        if operator == "exists":
            self.value_type.set("Boolean")
        self.type_box.configure(state="disabled" if numeric or operator == "exists" else "readonly")
        boolean = self.value_type.get() == "Boolean" and operator != "in"
        self.value_entry.grid_remove()
        self.boolean_box.grid_remove()
        self.upper_entry.grid_remove()
        if boolean:
            self.boolean_box.grid(row=0, column=0, sticky="ew")
            if self.value.get() not in ("true", "false"):
                self.value.set("true")
        else:
            self.value_entry.grid(row=0, column=0, sticky="ew")
            null_value = self.value_type.get() == "Null" and operator != "in"
            self.value_entry.configure(state="disabled" if null_value else "normal")
        if operator == "range":
            self.upper_entry.grid(row=0, column=1, padx=(5, 0))

    def condition(self):
        operator = OPERATIONS[self.operation.get()]
        value_type = self.value_type.get()
        if operator == "in":
            parts = next(csv_parts(self.value.get()), [])
            value = [typed_value(part.strip(), value_type) for part in parts]
        elif operator == "range":
            value = [typed_value(self.value.get(), "Number"), typed_value(self.upper.get(), "Number")]
        else:
            value = typed_value(self.value.get(), value_type)
        return dict(field=self.field.get(), op=operator, value=value)


def csv_parts(value):
    # quoted values also support text containing commas.
    return csv.reader(io.StringIO(value), skipinitialspace=True, strict=True)


class FilterBuilder(ttk.LabelFrame):
    def __init__(self, parent):
        super().__init__(parent, text="Metadata conditions", padding=10)
        self.fields = {}
        self.rows = []
        self.combination = tk.StringVar(value="All conditions (AND)")
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Label(toolbar, text="Match:").pack(side="left")
        ttk.Combobox(toolbar, textvariable=self.combination, state="readonly", width=23,
                     values=("All conditions (AND)", "Any condition (OR)")).pack(side="left", padx=8)
        ttk.Button(toolbar, text="Add condition", command=self.add_row).pack(side="left")
        ttk.Label(self, text="Field / condition / value type / value. For 'one of', separate values "
                  "with commas. For 'between', enter lower then upper.").pack(anchor="w", pady=(0, 6))
        viewport = ttk.Frame(self)
        viewport.pack(fill="x")
        viewport.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewport, height=36, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.row_container = ttk.Frame(self.canvas)
        window = self.canvas.create_window(0, 0, anchor="nw", window=self.row_container)
        self.row_container.bind("<Configure>", lambda event: self.resize_rows())
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(window, width=event.width))

    def resize_rows(self):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"),
                              height=min(140, max(36, self.row_container.winfo_reqheight())))

    def set_fields(self, fields):
        self.fields = fields
        for row in self.rows:
            row.destroy()
        self.rows.clear()
        self.add_row()

    def add_row(self):
        if len(self.rows) >= 16:
            return
        row = FilterRow(self.row_container, self.fields, self.remove_row)
        row.pack(fill="x", pady=3)
        self.rows.append(row)

    def remove_row(self, row):
        self.rows.remove(row)
        row.destroy()

    def expression(self):
        if not self.rows:
            raise ValidationError("Add at least one metadata condition.")
        operator = "and" if self.combination.get().startswith("All") else "or"
        return dict(op=operator, conditions=[row.condition() for row in self.rows])
