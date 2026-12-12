"""Tkinter GUI。2ファイルを選択して等価判定を行う。"""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .compare import Options, compare, format_report
from .dxf import DxfError, parse_document, read_bytes


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("DXF Checker — 2つのDXFが真に等しいかを判定する")
        self.geometry("760x640")
        self.minsize(640, 520)

        self.path_a = tk.StringVar()
        self.path_b = tk.StringVar()
        self.tol = tk.StringVar(value="0.001")
        self.ignore_layer = tk.BooleanVar(value=False)
        self.ignore_text = tk.BooleanVar(value=False)
        self.ignore_attrs = tk.BooleanVar(value=False)

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        self._file_row(frame, 0, "DXF A", self.path_a)
        self._file_row(frame, 1, "DXF B", self.path_b)

        ttk.Label(frame, text="許容差").grid(
            row=2, column=0, sticky="e", padx=(0, 8), pady=4
        )
        tol_row = ttk.Frame(frame)
        tol_row.grid(row=2, column=1, sticky="w", pady=4)
        ttk.Entry(tol_row, textvariable=self.tol, width=12).pack(side="left")
        ttk.Label(
            tol_row, text="（DXF 単位、通常 mm。座標がこの範囲内で一致すれば等しい）"
        ).pack(side="left", padx=(6, 0))

        options = ttk.Frame(frame)
        options.grid(row=3, column=1, sticky="w", pady=4)
        ttk.Checkbutton(
            options, text="レイヤ名を無視", variable=self.ignore_layer
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            options, text="TEXT/MTEXT を無視", variable=self.ignore_text
        ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            options, text="色・線種等の属性を無視", variable=self.ignore_attrs
        ).pack(side="left")

        ttk.Button(frame, text="判定する", command=self._judge).grid(
            row=4, column=1, sticky="w", pady=8
        )

        self.verdict = tk.Label(
            frame, text="ファイルを選択して「判定する」を押すこと。",
            font=("", 14, "bold"), anchor="w",
        )
        self.verdict.grid(row=5, column=0, columnspan=3, sticky="we", pady=4)

        self.output = scrolledtext.ScrolledText(frame, wrap="none")
        self.output.grid(
            row=6, column=0, columnspan=3, sticky="nsew", pady=4
        )
        frame.rowconfigure(6, weight=1)

    def _file_row(self, frame, row, label, variable) -> None:
        ttk.Label(frame, text=label).grid(
            row=row, column=0, sticky="e", padx=(0, 8), pady=4
        )
        ttk.Entry(frame, textvariable=variable).grid(
            row=row, column=1, sticky="we", pady=4
        )
        ttk.Button(
            frame,
            text="選択…",
            command=lambda: self._choose(variable),
        ).grid(row=row, column=2, padx=(8, 0), pady=4)

    def _choose(self, variable: tk.StringVar) -> None:
        path = filedialog.askopenfilename(
            title="DXF ファイルを選択",
            filetypes=[("DXF ファイル", "*.dxf"), ("すべてのファイル", "*.*")],
        )
        if path:
            variable.set(path)

    def _judge(self) -> None:
        path_a = self.path_a.get().strip()
        path_b = self.path_b.get().strip()
        if not path_a or not path_b:
            messagebox.showwarning(
                "DXF Checker", "DXF A と DXF B の両方を指定すること。"
            )
            return
        try:
            tol = float(self.tol.get())
            if tol <= 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "DXF Checker", "許容差は正の数値で入力すること。"
            )
            return
        opts = Options(
            tol=tol,
            ignore_layer=self.ignore_layer.get(),
            ignore_text=self.ignore_text.get(),
            ignore_attrs=self.ignore_attrs.get(),
        )
        try:
            data_a = read_bytes(path_a)
            data_b = read_bytes(path_b)
            doc_a = parse_document(data_a)
            doc_b = parse_document(data_b)
        except (OSError, DxfError) as exc:
            self.verdict.config(text="エラー", fg="#b00020")
            self._show(f"エラー: {exc}")
            return
        comp = compare(data_a, data_b, doc_a, doc_b, opts)
        if comp.equal:
            self.verdict.config(
                text=f"等しい（レベル{comp.level}）", fg="#0a7d28"
            )
        else:
            self.verdict.config(text="等しくない", fg="#b00020")
        self._show(format_report(comp, path_a, path_b, opts, doc_a, doc_b))

    def _show(self, text: str) -> None:
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
