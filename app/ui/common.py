"""small shared native-widget and export helpers."""
import csv
import io
import json
import tkinter as tk
from tkinter import filedialog, ttk


def table(parent, columns, height=8):
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(frame, columns=[key for key, _ in columns], show="headings", height=height)
    for key, label in columns:
        tree.heading(key, text=label)
        tree.column(key, width=150, minwidth=65)
    vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    return frame, tree


def text_panel(parent, height=10):
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    text = tk.Text(frame, wrap="word", height=height, width=60, state="disabled")
    scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=scrollbar.set)
    text.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")
    return frame, text


def set_text(widget, content):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", content)
    widget.configure(state="disabled")


def inspect_record(root, record):
    window = tk.Toplevel(root)
    window.title(f"Record: {record['id']}")
    window.geometry("750x500")
    frame, text = text_panel(window)
    frame.pack(fill="both", expand=True, padx=10, pady=10)
    set_text(text, json.dumps(record, indent=2, ensure_ascii=False))
    ttk.Button(window, text="Close", command=window.destroy).pack(pady=(0, 10))


def short_json(value, maximum=200):
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= maximum else text[:maximum] + "…"


def csv_value(value):
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def results_csv(results):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("rank", "id", "distance_squared_l2", "metadata", "description"))
    for result in results:
        writer.writerow((result["rank"], csv_value(result["id"]), result["distance"],
                         csv_value(json.dumps(result["metadata"], ensure_ascii=False)),
                         csv_value(result["description"])))
    return stream.getvalue()


def save_path(root, extension, name):
    return filedialog.asksaveasfilename(parent=root, initialfile=name,
                                      defaultextension=extension,
                                      filetypes=[(extension.lstrip(".").upper(), "*" + extension)])
