"""Keep PDF libraries and filesystem transactions outside the Tk process."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import core


def plan_data(plan):
    return {"folder": str(plan.folder), "rows": [
        {"files": [str(p) for p in r.files], "new_stem": r.new_stem,
         "status": r.status, "detail": r.detail,
         "entries": [{"source": str(e.source), "target": str(e.target), "digest": e.digest} for e in r.entries]}
        for r in plan.rows]}


def data_plan(data):
    return core.Plan(Path(data["folder"]), [
        core.Row([Path(p) for p in r["files"]], r["new_stem"], r["status"], r["detail"],
                 [core.Entry(Path(e["source"]), Path(e["target"]), e["digest"]) for e in r["entries"]])
        for r in data["rows"]])


def perform(request):
    action = request["action"]
    logging.info("Starting job: %s", action)
    if action == "scan":
        result = plan_data(core.scan(Path(request["folder"]), request.get("recursive", False)))
    elif action == "apply":
        result = str(core.apply(data_plan(request["plan"])))
    elif action == "restore":
        result = core.restore(Path(request["journal"]))
    else:
        raise ValueError("未知操作")
    logging.info("Finished job: %s", action)
    return result


def worker_main(directory):
    directory = Path(directory)
    response = directory / "response.json"
    try:
        request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
        data = {"ok": True, "value": perform(request)}
    except Exception as exc:
        logging.exception("Job failed")
        data = {"ok": False, "error": str(exc), "traceback": traceback.format_exc()}
    temp = response.with_suffix(".writing")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, response)
    return 0


class Job:
    def __init__(self, request):
        self.directory = tempfile.TemporaryDirectory(prefix="railway-job-")
        folder = Path(self.directory.name)
        (folder / "request.json").write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--worker", str(folder)]
        else:
            command = [sys.executable, str(Path(__file__).with_name("launcher.py")), "--worker", str(folder)]
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        except Exception:
            self.directory.cleanup()
            raise

    def result(self):
        code = self.process.poll()
        if code is None:
            return None
        try:
            path = Path(self.directory.name) / "response.json"
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
            return {"ok": False, "error": f"处理进程意外结束（退出码 {code}）。\n界面已保留，操作记录仍可用于恢复；请点击“撤销 / 恢复”。"}
        finally:
            self.directory.cleanup()
