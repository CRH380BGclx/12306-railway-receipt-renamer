"""Windows desktop interface for railway receipt renaming."""
from __future__ import annotations

import argparse
import ctypes
import os
import logging
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import core
import backend
import diagnostics


class App:
    def __init__(self, root, initial_folder=None):
        self.root = root
        self.plan = None
        self.busy = False
        self.job = None
        self.job_done = None
        self.folder = tk.StringVar()
        self.recursive = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="请选择存放铁路电子客票的文件夹。")
        self.details = tk.StringVar(value="选中一行，可在这里查看文件路径和处理说明。")
        self.root.title(f"{core.APP_NAME} {core.APP_VERSION}")
        self.root.report_callback_exception = self.callback_exception
        icon = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "app.ico"
        if icon.exists():
            self.root.iconbitmap(str(icon))
        self.root.geometry("1180x760")
        self.root.minsize(940, 640)
        self.root.configure(bg="#f4f6fa")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10))
        style.configure("TFrame", background="#f4f6fa")
        style.configure("TLabel", background="#f4f6fa", foreground="#23364c")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 23, "bold"), foreground="#173753")
        style.configure("Muted.TLabel", foreground="#66788c")
        style.configure("TButton", padding=(14, 9), background="#ffffff")
        style.map("TButton", background=[("active", "#e6eef8")])
        style.configure("Primary.TButton", foreground="white", background="#2563c4", font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Primary.TButton", background=[("disabled", "#b7c8df"), ("active", "#174fa6")], foreground=[("disabled", "#f1f5fa")])
        style.configure("Treeview", rowheight=34, background="#ffffff", fieldbackground="#ffffff", borderwidth=0)
        style.configure("Treeview.Heading", padding=(8, 10), font=("Microsoft YaHei UI", 10, "bold"), background="#e8eef5")
        style.map("Treeview", background=[("selected", "#dbeafe")], foreground=[("selected", "#173753")])
        style.configure("TCheckbutton", background="#f4f6fa")

        body = ttk.Frame(root, padding=26)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(6, weight=1)
        ttk.Label(body, text=core.APP_NAME, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(body, text="选择文件夹 · 核对预览 · 一键改名", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 20))

        selector = ttk.Frame(body)
        selector.grid(row=2, column=0, sticky="ew")
        selector.columnconfigure(0, weight=1)
        self.path_entry = ttk.Entry(selector, textvariable=self.folder, state="readonly", font=("Microsoft YaHei UI", 10))
        self.path_entry.grid(row=0, column=0, sticky="ew", ipady=8)
        self.browse = ttk.Button(selector, text="选择文件夹", command=self.choose, style="Primary.TButton")
        self.browse.grid(row=0, column=1, padx=(10, 0))

        options = ttk.Frame(body)
        options.grid(row=3, column=0, sticky="ew", pady=(12, 14))
        self.check = ttk.Checkbutton(options, text="包含子文件夹", variable=self.recursive, command=self.scan)
        self.check.pack(side="left")
        self.rescan = ttk.Button(options, text="重新扫描", command=self.scan)
        self.rescan.pack(side="left", padx=12)
        self.open_folder = ttk.Button(options, text="打开文件夹", command=self.open_directory)
        self.open_folder.pack(side="right")

        self.counts = tk.StringVar(value="0 张发票    /    0 个文件    /    0 个待改名    /    0 张已跳过")
        ttk.Label(body, textvariable=self.counts, font=("Microsoft YaHei UI", 11, "bold")).grid(row=4, column=0, sticky="w", pady=(0, 8))
        ttk.Label(body, text="命名示例：2026年01月21日11：15开 G1688福州南站-福州站 二等座", style="Muted.TLabel").grid(row=5, column=0, sticky="w", pady=(0, 12))

        table = ttk.Frame(body)
        table.grid(row=6, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("state", "old", "new", "types"), show="headings", selectmode="browse")
        for name, title, width, stretch in (("state", "状态", 90, False), ("old", "原文件名", 300, True), ("new", "新文件名", 540, True), ("types", "格式", 100, False)):
            self.tree.heading(name, text=title)
            self.tree.column(name, width=width, minwidth=width if not stretch else 200, stretch=stretch, anchor="w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.tag_configure("skip", foreground="#9a5b16")
        self.tree.tag_configure("done", foreground="#23774b")
        self.tree.bind("<<TreeviewSelect>>", self.selection)
        self.tree.bind("<Double-1>", self.open_file)

        ttk.Label(body, textvariable=self.details, style="Muted.TLabel", wraplength=1080).grid(row=7, column=0, sticky="ew", pady=(10, 12))
        actions = ttk.Frame(body)
        actions.grid(row=8, column=0, sticky="ew")
        self.undo = ttk.Button(actions, text="撤销 / 恢复", command=self.restore)
        self.undo.pack(side="left")
        self.export = ttk.Button(actions, text="导出预览", command=self.export_plan)
        self.export.pack(side="left", padx=10)
        self.execute = ttk.Button(actions, text="一键改名", style="Primary.TButton", command=self.apply)
        self.execute.pack(side="right")
        self.progress = ttk.Progressbar(body, mode="indeterminate")
        self.progress.grid(row=9, column=0, sticky="ew", pady=(16, 6))
        ttk.Label(body, textvariable=self.status, style="Muted.TLabel").grid(row=10, column=0, sticky="w")
        ttk.Label(body, text="适用于铁路电子客票 PDF / OFD。文件在本机处理；普通发票和扫描图片会跳过。", style="Muted.TLabel").grid(row=11, column=0, sticky="w", pady=(9, 0))
        self.refresh_buttons()
        self.poll_id = self.root.after(100, self.poll)
        if initial_folder:
            self.folder.set(str(Path(initial_folder).resolve()))
            self.root.after(250, self.scan)

    def refresh_buttons(self):
        folder_exists = bool(self.folder.get()) and Path(self.folder.get()).is_dir()
        for button in (self.browse, self.check):
            button.configure(state="disabled" if self.busy else "normal")
        for button in (self.rescan, self.open_folder, self.undo):
            button.configure(state="normal" if folder_exists and not self.busy else "disabled")
        self.export.configure(state="normal" if self.plan and self.plan.rows and not self.busy else "disabled")
        self.execute.configure(state="normal" if self.plan and self.plan.entries and not self.busy else "disabled")

    def callback_exception(self, typ, value, trace):
        logging.error("GUI callback failed", exc_info=(typ, value, trace))
        self.busy = False
        self.progress.stop()
        self.refresh_buttons()
        messagebox.showerror("操作未完成", f"{value}\n\n错误记录：{diagnostics.LOG_PATH}", parent=self.root)

    def run(self, request, done, status):
        if self.busy:
            return
        self.busy = True
        self.status.set(status)
        self.progress.start(12)
        self.refresh_buttons()
        try:
            self.job = backend.Job(request)
            self.job_done = done
        except Exception:
            self.busy = False
            self.progress.stop()
            self.refresh_buttons()
            raise

    def poll(self):
        self.poll_id = None
        try:
            if self.job is not None:
                response = self.job.result()
                if response is None:
                    return
                done = self.job_done
                self.job, self.job_done = None, None
                self.busy = False
                self.progress.stop()
                if not response["ok"]:
                    self.status.set("操作未完成，请查看提示。")
                    logging.error("Worker reported failure: %s", response.get("error"))
                    messagebox.showerror("操作未完成", response["error"], parent=self.root)
                else:
                    done(response["value"])
                self.refresh_buttons()
        except Exception:
            self.callback_exception(*sys.exc_info())
        finally:
            self.poll_id = self.root.after(100, self.poll)

    def choose(self):
        path = filedialog.askdirectory(title="选择铁路电子客票文件夹", initialdir=self.folder.get() or str(Path.home() / "Desktop"), parent=self.root)
        if path:
            self.folder.set(path)
            self.scan()

    def scan(self):
        if not self.folder.get() or self.busy:
            return
        self.plan = None
        self.tree.delete(*self.tree.get_children())
        self.counts.set("正在读取文件夹……")
        self.details.set("正在读取票面信息，完成后可核对预览。")
        folder, recursive = Path(self.folder.get()), self.recursive.get()
        self.run({"action": "scan", "folder": str(folder), "recursive": recursive},
                 lambda data: self.show_plan(backend.data_plan(data)), "正在扫描和识别铁路电子客票……")

    def show_plan(self, plan):
        self.plan = plan
        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(plan.rows):
            tag = "skip" if row.status == "已跳过" else "done" if row.status in ("无需改名", "已完成") else ""
            self.tree.insert("", "end", iid=str(index), values=(row.status, row.files[0].stem, row.new_stem, " + ".join(p.suffix[1:].upper() for p in row.files)), tags=(tag,))
        count = sum(len(r.files) for r in plan.rows)
        skipped = sum(r.status == "已跳过" for r in plan.rows)
        self.counts.set(f"{len(plan.rows)} 张发票    /    {count} 个文件    /    {len(plan.entries)} 个待改名    /    {skipped} 张已跳过")
        self.status.set("扫描完成。核对新文件名后，点击“一键改名”。" if plan.entries else "扫描完成，没有需要改名的文件。")
        self.details.set("选中一行查看说明；双击可打开原文件。" if plan.rows else "该文件夹中没有 PDF 或 OFD 文件。")

    def selection(self, event=None):
        selected = self.tree.selection()
        if selected and self.plan:
            row = self.plan.rows[int(selected[0])]
            self.details.set(f"{row.detail}\n{row.files[0]}")

    def open_file(self, event=None):
        selected = self.tree.selection()
        if selected and self.plan and not self.busy:
            row = self.plan.rows[int(selected[0])]
            path = next((p for p in row.files if p.suffix.lower() == ".pdf"), row.files[0])
            try:
                os.startfile(path)
            except OSError as exc:
                messagebox.showerror("无法打开", str(exc), parent=self.root)

    def open_directory(self):
        try:
            os.startfile(self.folder.get())
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc), parent=self.root)

    def apply(self):
        if not self.plan or not self.plan.entries:
            return
        plan = self.plan
        self.run({"action": "apply", "plan": backend.plan_data(plan)}, self.applied,
                 f"正在改名 {len(plan.entries)} 个文件，并校验文件内容……")

    def applied(self, journal):
        count = len(self.plan.entries)
        for row in self.plan.rows:
            if row.entries:
                row.files = [p.with_name(row.new_stem + p.suffix) for p in row.files]
                row.entries = []
                row.status = "已完成"
        self.show_plan(self.plan)
        self.status.set(f"完成：{count} 个文件已改名，文件内容校验通过。可点击“撤销 / 恢复”还原。")
        messagebox.showinfo("改名完成", f"成功改名 {count} 个文件。\nPDF / OFD 已同步处理，内容校验通过。\n\n如需还原，点击“撤销 / 恢复”。", parent=self.root)

    def restore(self):
        folder = Path(self.folder.get()).resolve()
        try:
            history = core.latest_history(folder)
            if not history:
                messagebox.showinfo("没有可撤销的操作", "此文件夹没有可撤销的改名记录。", parent=self.root)
                return
            journal, record = history
        except Exception as exc:
            messagebox.showerror("无法读取记录", str(exc), parent=self.root)
            return
        count = len(record["entries"])
        if not messagebox.askyesno("还原文件名", f"将最近一次操作涉及的 {count} 个文件恢复为原文件名。\n\n是否继续？", parent=self.root):
            return
        def done(count):
            self.status.set(f"已恢复 {count} 个文件的原文件名。")
            messagebox.showinfo("恢复完成", f"已恢复 {count} 个文件的原文件名。", parent=self.root)
            self.root.after(100, self.scan)
        self.run({"action": "restore", "journal": str(journal)}, done, "正在校验文件并恢复原文件名……")

    def export_plan(self):
        path = filedialog.asksaveasfilename(title="导出改名预览", initialfile="铁路发票改名预览.csv", defaultextension=".csv", filetypes=[("CSV 文件", "*.csv")], parent=self.root)
        if path:
            try:
                core.export_csv(self.plan, Path(path))
                self.status.set(f"预览已导出到：{path}")
            except OSError as exc:
                messagebox.showerror("导出失败", str(exc), parent=self.root)

    def close(self):
        if self.busy:
            messagebox.showinfo("正在处理", "正在处理文件，请等待本次操作结束后关闭。", parent=self.root)
        else:
            if self.poll_id is not None:
                self.root.after_cancel(self.poll_id)
                self.poll_id = None
            self.root.destroy()


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder")
    args = parser.parse_args()
    root = tk.Tk()
    application = App(root, args.folder)
    root.application = application
    root.mainloop()


if __name__ == "__main__":
    main()
