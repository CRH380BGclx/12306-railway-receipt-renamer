"""Railway e-ticket parser and transactional Windows file renamer."""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

APP_NAME = "中国铁路12306铁路发票改名助手"
APP_VERSION = "1.2.1"
HISTORY = ".railway_rename_history"
DATE = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
TIME = re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})\s*开")
TRAIN = re.compile(r"[A-Z]?\d{1,5}(?:/[A-Z]?\d{1,5})?")
SEAT = re.compile(r"优选一等(?:座)?|商务座|特等座|一等座|二等座|一等卧|二等卧|高级软卧|动卧|软卧|硬卧|软座|硬座|无座")
STATUSES = ("差额退票", "退票改签", "始发改签", "改签", "退票")


@dataclass
class Entry:
    source: Path
    target: Path
    digest: str


@dataclass
class Row:
    files: list[Path]
    new_stem: str = ""
    status: str = "待改名"
    detail: str = ""
    entries: list[Entry] = field(default_factory=list)


@dataclass
class Plan:
    folder: Path
    rows: list[Row]

    @property
    def entries(self):
        return [entry for row in self.rows for entry in row.entries]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parse_ofd(path: Path):
    objects = []
    with zipfile.ZipFile(path) as archive:
        pages = sorted(n for n in archive.namelist()
                       if re.search(r"(?:^|/)Pages/[^/]+/Content\.xml$", n, re.I))
        if len(pages) != 1:
            raise ValueError("仅支持一页一张的铁路电子客票")
        info = archive.getinfo(pages[0])
        if info.file_size > 8_000_000:
            raise ValueError("OFD 页面数据过大")
        root = ET.fromstring(archive.read(pages[0]))
        for obj in root.iter():
            if obj.tag.rsplit("}", 1)[-1] != "TextObject":
                continue
            try:
                x, y, *_ = map(float, obj.attrib["Boundary"].split())
                codes = [n for n in obj.iter() if n.tag.rsplit("}", 1)[-1] == "TextCode"]
                for code in codes:
                    text = "".join(code.itertext()).strip()
                    if text:
                        objects.append((x + float(code.get("X", "0")), y, text))
            except (KeyError, ValueError):
                continue
    return fields_from_objects(objects, ofd=True)


def parse_pdf(path: Path):
    import pypdfium2

    with pypdfium2.PdfDocument(path) as document:
        if len(document) != 1:
            raise ValueError("仅支持未加密、一页一张的铁路电子客票")
        page = document[0]
        text = page.get_textpage()
        width, height = page.get_size()

        def region(left, top, right, bottom):
            # PDF coordinates start at the bottom, unlike the OFD grid.
            return text.get_text_bounded(left * width / 210, (140 - bottom) * height / 140,
                                         right * width / 210, (140 - top) * height / 140)

        heading = text.get_text_bounded()
        objects = [
            (0, 0, heading),
            (9, 46, region(7, 41, 80, 56)),
            (95, 29, region(80, 25, 120, 37)),
            (9, 29, region(8, 25, 80, 36)),
            (135, 29, region(120, 25, 205, 36)),
            (135, 46, region(120, 42, 205, 54)),
            (78, 46, region(70, 42, 120, 54)),
        ]
    return fields_from_objects(objects, ofd=False)


def fields_from_objects(objects, ofd=True):
    text = " ".join(t for _, _, t in objects)
    if "铁路电子客票" not in text.replace(" ", ""):
        raise ValueError("不是受支持的铁路电子客票，或没有可读取的文字")
    dates = []
    times = []
    for x, y, value in objects:
        if 41 <= y <= 56 and x < 80:
            dates.extend(DATE.finditer(value))
            times.extend(TIME.finditer(value))
    if len(dates) != 1 or len(times) != 1:
        raise ValueError("无法唯一确定乘车日期和开车时间")
    year, month, day = map(int, dates[0].groups())
    hour, minute = map(int, times[0].groups())
    dt = datetime(year, month, day, hour, minute)

    train_candidates = []
    for x, y, value in objects:
        value = re.sub(r"\s+", "", value).upper()
        if 25 <= y <= 37 and 80 <= x <= 120 and TRAIN.fullmatch(value):
            train_candidates.append(value)
    trains = set(train_candidates)
    if len(trains) != 1:
        raise ValueError("无法唯一确定车次")

    stations = [[], []]
    for x, y, value in objects:
        value = re.sub(r"\s+", "", value)
        if 25 <= y <= 36 and re.fullmatch(r"[\u4e00-\u9fff]+", value):
            if value == "站":
                continue
            if x < 80:
                stations[0].append((x, value))
            elif x > 110:
                stations[1].append((x, value))
    result = []
    for values in stations:
        name = "".join(v for _, v in sorted(values))
        if not name or len(name) > 18:
            raise ValueError("无法确定出发站或到达站")
        result.append(name if name.endswith("站") else name + "站")

    seat_text = " ".join(t for x, y, t in objects if x > 120 and 42 <= y <= 56)
    seat_matches = set(SEAT.findall(seat_text))
    # Standing tickets may still print '二等座' as the fare class on the right.
    if any("无座" in t for x, y, t in objects if 70 <= x <= 120 and 42 <= y <= 56):
        seat_matches = {"无座"}
    if len(seat_matches) != 1:
        raise ValueError("无法唯一确定席别")
    status = next((word for word in STATUSES if word in text), "")
    stem = (f"{dt:%Y年%m月%d日%H：%M}开 {next(iter(trains))}"
            f"{result[0]}-{result[1]} {next(iter(seat_matches))}")
    if status:
        stem += " " + status
    # '/' can appear on tickets with two train numbers.
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "－", stem).rstrip(" .")


def scan(folder: Path, recursive=False, progress=None) -> Plan:
    folder = folder.resolve()
    if not folder.is_dir():
        raise ValueError("请选择一个存在的文件夹")
    if unresolved_history(folder):
        raise ValueError("检测到上次操作未完成，请先点击“撤销 / 恢复”恢复原文件名")
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    groups = {}
    for path in iterator:
        if not path.is_file() or path.is_symlink() or HISTORY in path.parts:
            continue
        if path.suffix.lower() not in (".pdf", ".ofd"):
            continue
        key = (str(path.parent).casefold(), path.stem.casefold())
        groups.setdefault(key, []).append(path)
    rows = []
    for index, files in enumerate(sorted(groups.values(), key=lambda fs: str(fs[0]).casefold())):
        row = Row(sorted(files, key=lambda p: p.suffix.lower()))
        rows.append(row)
        try:
            ofds = [p for p in files if p.suffix.lower() == ".ofd"]
            pdfs = [p for p in files if p.suffix.lower() == ".pdf"]
            if len(ofds) > 1 or len(pdfs) > 1:
                raise ValueError("同名同格式文件重复")
            if ofds:
                row.new_stem = parse_ofd(ofds[0])
            else:
                row.new_stem = parse_pdf(pdfs[0])
            row.detail = "OFD 识别，同名 PDF 同步改名" if ofds and pdfs else "单个 OFD" if ofds else "PDF 文字识别"
        except Exception as exc:
            row.status, row.detail = "已跳过", str(exc)
        if progress:
            progress(index + 1, len(groups))

    # Reserve names outside this batch; process already-correct names first.
    candidates = {p for r in rows if r.new_stem and r.status != "已跳过" for p in r.files}
    reserved = {str(p).casefold() for parent in {p.parent for p in candidates}
                for p in parent.iterdir() if p not in candidates}
    def already_named(row):
        return row.files[0].stem == row.new_stem or bool(re.fullmatch(
            re.escape(row.new_stem) + r"（(?:[2-9]|[1-9]\d+)）", row.files[0].stem))

    ordered = sorted((r for r in rows if r.new_stem and r.status != "已跳过"),
                     key=lambda r: (not already_named(r), str(r.files[0]).casefold()))
    for row in ordered:
        base, sequence = row.new_stem, 1
        retained = row.files[0].stem if already_named(row) else None
        while True:
            stem = retained or (base if sequence == 1 else f"{base}（{sequence}）")
            targets = [p.with_name(stem + p.suffix) for p in row.files]
            if not any(str(p).casefold() in reserved for p in targets):
                break
            retained = None
            sequence += 1
        reserved.update(str(p).casefold() for p in targets)
        row.new_stem = stem
        try:
            row.entries = [Entry(p, target, digest(p)) for p, target in zip(row.files, targets) if p != target]
            if not row.entries:
                row.status = "无需改名"
            elif sequence > 1:
                row.detail += "；重名自动加序号"
        except OSError as exc:
            row.entries = []
            row.status, row.detail = "已跳过", str(exc)
    return Plan(folder, rows)


def export_csv(plan: Plan, path: Path):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["状态", "原文件", "新文件", "说明"])
        for row in plan.rows:
            for p in row.files:
                new = p.with_name(row.new_stem + p.suffix) if row.new_stem else None
                writer.writerow([row.status, str(p), str(new) if new else "", row.detail])


def write_journal(path: Path, record):
    temp = path.with_suffix(".writing")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def histories(folder: Path):
    history_dir = folder / HISTORY
    results = []
    if not history_dir.exists():
        return results
    for path in sorted(history_dir.glob("*.json"), reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise ValueError(f"撤销记录损坏，请先保留记录并联系支持：{path}")
        if record.get("version") != 1 or not isinstance(record.get("entries"), list):
            raise ValueError(f"无法读取撤销记录：{path}")
        results.append((path, record))
    return results


def unresolved_history(folder: Path):
    return next(((p, r) for p, r in histories(folder)
                 if r.get("state") not in ("committed", "restored")), None)


def latest_history(folder: Path):
    pending = unresolved_history(folder)
    return pending or next(((p, r) for p, r in histories(folder) if r.get("state") == "committed"), None)


def safe_path(folder: Path, relative: str):
    folder = folder.resolve()
    path = (folder / relative).resolve()
    if not path.is_relative_to(folder) or HISTORY in path.relative_to(folder).parts:
        raise ValueError("撤销记录中的文件路径无效")
    return path


def restore(journal: Path, record=None):
    record = record or json.loads(journal.read_text(encoding="utf-8"))
    folder = journal.parent.parent.resolve()
    used, located = set(), []
    for item in record["entries"]:
        keys = ("undo_temp", "temp", "current", "new", "old")
        found = None
        for key in keys:
            if not item.get(key):
                continue
            candidate = safe_path(folder, item[key])
            if candidate in used or not candidate.is_file():
                continue
            if digest(candidate) == item["sha256"]:
                found = candidate
                break
        if found is None:
            raise ValueError(f"文件缺失或内容已改变，无法安全恢复：{item['new']}")
        used.add(found)
        located.append((item, found, safe_path(folder, item["old"])))
    for item, current, old in located:
        if old.exists() and old not in used:
            raise FileExistsError(f"原文件名被其他文件占用：{old.name}")
    token = uuid.uuid4().hex
    record["state"] = "restoring"
    if all(old not in used or old == current for item, current, old in located):
        # Normal undo does not involve name cycles. Rename directly so an
        # interruption never needlessly turns every receipt into a temp file.
        write_journal(journal, record)
        for index, (item, current, old) in enumerate(located):
            logging.info("Restoring file %s of %s", index + 1, len(located))
            if current != old:
                current.rename(old)
            item["current"] = item["old"]
            write_journal(journal, record)
        record["state"] = "restored"
        write_journal(journal, record)
        return len(located)
    for index, (item, current, old) in enumerate(located):
        item["current"] = str(current.relative_to(folder))
        temp = current.with_name(f".__railway_restore_{token}_{index}{current.suffix}")
        item["undo_temp"] = str(temp.relative_to(folder))
    write_journal(journal, record)
    for item, current, old in located:
        temp = safe_path(folder, item["undo_temp"])
        current.rename(temp)
        item["current"] = item["undo_temp"]
        write_journal(journal, record)
    for item, current, old in located:
        safe_path(folder, item["undo_temp"]).rename(old)
        item["current"] = item["old"]
        write_journal(journal, record)
    record["state"] = "restored"
    write_journal(journal, record)
    return len(located)


def apply(plan: Plan, progress=None):
    entries = plan.entries
    if not entries:
        raise ValueError("没有需要改名的文件")
    if unresolved_history(plan.folder):
        raise ValueError("有未完成的操作，请先恢复")
    sources = {e.source for e in entries}
    targets = [str(e.target).casefold() for e in entries]
    if len(targets) != len(set(targets)):
        raise ValueError("目标文件名重复，请重新扫描")
    for entry in entries:
        if entry.source.parent != entry.target.parent:
            raise ValueError("改名不能移动到其他目录")
        if entry.target.exists() and entry.target not in sources:
            raise FileExistsError(f"目标已存在，请重新扫描：{entry.target.name}")
        if digest(entry.source) != entry.digest:
            raise ValueError(f"扫描后文件内容发生变化，请重新扫描：{entry.source.name}")

    token = uuid.uuid4().hex
    history_dir = plan.folder / HISTORY
    history_dir.mkdir(exist_ok=True)
    journal = history_dir / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{token[:6]}.json"
    record = {"version": 1, "state": "staging", "created": datetime.now().isoformat(), "entries": []}
    for index, entry in enumerate(entries):
        temp = entry.source.with_name(f".__railway_rename_{token}_{index}{entry.source.suffix}")
        record["entries"].append({"old": str(entry.source.relative_to(plan.folder)),
                                   "new": str(entry.target.relative_to(plan.folder)),
                                   "temp": str(temp.relative_to(plan.folder)),
                                   "current": str(entry.source.relative_to(plan.folder)),
                                   "sha256": entry.digest})
    write_journal(journal, record)
    try:
        needs_staging = any(e.target in sources for e in entries)
        if needs_staging:
            for item in record["entries"]:
                safe_path(plan.folder, item["old"]).rename(safe_path(plan.folder, item["temp"]))
                item["current"] = item["temp"]
                write_journal(journal, record)
        record["state"] = "committing"
        write_journal(journal, record)
        for index, item in enumerate(record["entries"]):
            logging.info("Renaming file %s of %s", index + 1, len(entries))
            safe_path(plan.folder, item["current"]).rename(safe_path(plan.folder, item["new"]))
            item["current"] = item["new"]
            write_journal(journal, record)
            if progress:
                progress(index + 1, len(entries))
        for item in record["entries"]:
            if digest(safe_path(plan.folder, item["new"])) != item["sha256"]:
                raise ValueError("改名后文件完整性验证未通过")
        record["state"] = "committed"
        write_journal(journal, record)
    except Exception as exc:
        try:
            restore(journal, record)
        except Exception as recovery_error:
            raise RuntimeError(f"操作中断：{exc}\n请点击“撤销 / 恢复”继续恢复。\n{recovery_error}") from exc
        raise RuntimeError(f"改名未完成，已恢复原文件名。\n{exc}") from exc
    return journal
