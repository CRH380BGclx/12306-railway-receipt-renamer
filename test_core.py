import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import core

SAMPLE = "2026年01月21日11：15开 G1688福州南站-福州站 二等座"


def ticket(folder, stem, seat="二等座", standing=False, train="G1688", extensions=(".ofd", ".pdf")):
    texts = [(9, 47, "2026年01月21日"), (44, 47, "11:15开"),
             (9, 28.8, "福州南"), (117, 28.8, "福州"), (85.5, 29.7, train),
             (127, 47, seat), (75, 47, "无座" if standing else "02车03F号"),
             (60, 6, "电子发票（铁路电子客票）")]
    xml = '<ofd:Page xmlns:ofd="http://www.ofdspec.org/2016">' + "".join(
        f'<ofd:TextObject Boundary="{x} {y} 70 9"><ofd:TextCode X="0">{value}</ofd:TextCode></ofd:TextObject>'
        for x, y, value in texts) + "</ofd:Page>"
    for ext in extensions:
        path = folder / (stem + ext)
        if ext.lower() == ".ofd":
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Doc_0/Pages/Page_0/Content.xml", xml)
        else:
            path.write_bytes(b"paired PDF " + stem.encode())


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_pair_rename_undo_preserves_bytes(self):
        ticket(self.folder, "001")
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        plan = core.scan(self.folder)
        self.assertEqual(len(plan.entries), 2)
        self.assertEqual(plan.rows[0].new_stem, SAMPLE)
        journal = core.apply(plan)
        for ext in (".pdf", ".ofd"):
            self.assertEqual((self.folder / (SAMPLE + ext)).read_bytes(), before["001" + ext])
        self.assertEqual(len(core.scan(self.folder).entries), 0)
        self.assertEqual(core.restore(journal), 2)
        for name, data in before.items():
            self.assertEqual((self.folder / name).read_bytes(), data)

    def test_collision_over_ten_idempotent(self):
        for i in range(12):
            ticket(self.folder, f"{i:03}")
        plan = core.scan(self.folder)
        self.assertEqual(len({e.target for e in plan.entries}), 24)
        core.apply(plan)
        self.assertFalse(core.scan(self.folder).entries)
        ticket(self.folder, "incoming")
        plan = core.scan(self.folder)
        self.assertEqual(len(plan.entries), 2)
        self.assertTrue(all("（13）" in e.target.stem for e in plan.entries))

    def test_collision_with_unrecognized_file(self):
        ticket(self.folder, "001")
        occupied = self.folder / (SAMPLE + ".pdf")
        occupied.write_bytes(b"not a ticket")
        plan = core.scan(self.folder)
        self.assertEqual(len(plan.entries), 2)
        self.assertTrue(all("（2）" in e.target.stem for e in plan.entries))
        core.apply(plan)
        self.assertEqual(occupied.read_bytes(), b"not a ticket")

    def test_changed_source_stops_before_mutation(self):
        ticket(self.folder, "001")
        plan = core.scan(self.folder)
        (self.folder / "001.pdf").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "变化"):
            core.apply(plan)
        self.assertTrue((self.folder / "001.ofd").exists())
        self.assertFalse((self.folder / core.HISTORY).exists())

    def test_changed_destination_stops_before_mutation(self):
        ticket(self.folder, "001")
        plan = core.scan(self.folder)
        (self.folder / (SAMPLE + ".pdf")).write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            core.apply(plan)
        self.assertTrue((self.folder / "001.ofd").exists())

    def test_transaction_failure_rolls_back(self):
        ticket(self.folder, "001")
        plan = core.scan(self.folder)
        real_rename = Path.rename
        calls = 0
        def injected(path, target):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise PermissionError("injected lock")
            return real_rename(path, target)
        with patch.object(Path, "rename", injected):
            with self.assertRaisesRegex(RuntimeError, "已恢复"):
                core.apply(plan)
        self.assertTrue((self.folder / "001.pdf").exists())
        self.assertTrue((self.folder / "001.ofd").exists())
        self.assertFalse(list(self.folder.glob(".__railway*")))

    def test_undo_rejects_changed_contents(self):
        ticket(self.folder, "001")
        journal = core.apply(core.scan(self.folder))
        (self.folder / (SAMPLE + ".pdf")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            core.restore(journal)
        self.assertTrue((self.folder / (SAMPLE + ".ofd")).exists())

    def test_interrupted_operation_recovery(self):
        ticket(self.folder, "001")
        plan = core.scan(self.folder)
        real_rename = Path.rename
        calls = 0
        def interrupted(path, target):
            nonlocal calls
            calls += 1
            result = real_rename(path, target)
            if calls == 2:
                raise KeyboardInterrupt()
            return result
        with patch.object(Path, "rename", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                core.apply(plan)
        with self.assertRaisesRegex(ValueError, "未完成"):
            core.scan(self.folder)
        journal, record = core.latest_history(self.folder)
        core.restore(journal)
        self.assertTrue((self.folder / "001.pdf").exists())
        self.assertTrue((self.folder / "001.ofd").exists())

    def test_seat_variants_and_numeric_train(self):
        for seat in ("二等卧", "优选一等", "商务座"):
            ticket(self.folder, seat, seat=seat, extensions=(".ofd",))
            self.assertTrue(core.parse_ofd(self.folder / (seat + ".ofd")).endswith(seat))
        ticket(self.folder, "standing", standing=True, train="4326", extensions=(".ofd",))
        stem = core.parse_ofd(self.folder / "standing.ofd")
        self.assertIn("4326", stem)
        self.assertTrue(stem.endswith("无座"))

    def test_recursive_and_uppercase_extensions(self):
        child = self.folder / "child"
        child.mkdir()
        ticket(child, "001", extensions=(".OFD", ".PDF"))
        self.assertFalse(core.scan(self.folder).rows)
        plan = core.scan(self.folder, recursive=True)
        self.assertEqual(len(plan.entries), 2)
        journal = core.apply(plan)
        self.assertTrue((child / (SAMPLE + ".PDF")).exists())
        core.restore(journal)
        self.assertTrue((child / "001.PDF").exists())

    def test_non_ticket_pdf_and_corrupt_ofd_skipped(self):
        (self.folder / "001.ofd").write_bytes(b"broken")
        (self.folder / "other.pdf").write_bytes(b"nonpdf")
        plan = core.scan(self.folder)
        self.assertEqual(len(plan.rows), 2)
        self.assertTrue(all(r.status == "已跳过" for r in plan.rows))
        self.assertFalse(plan.entries)

    def test_filename_swap_and_undo(self):
        a, b = self.folder / "a.pdf", self.folder / "b.pdf"
        a.write_bytes(b"receipt A")
        b.write_bytes(b"receipt B")
        plan = core.Plan(self.folder, [core.Row([a], entries=[core.Entry(a, b, core.digest(a))]),
                                       core.Row([b], entries=[core.Entry(b, a, core.digest(b))])])
        journal = core.apply(plan)
        self.assertEqual(a.read_bytes(), b"receipt B")
        self.assertEqual(b.read_bytes(), b"receipt A")
        core.restore(journal)
        self.assertEqual(a.read_bytes(), b"receipt A")
        self.assertEqual(b.read_bytes(), b"receipt B")


if __name__ == "__main__":
    unittest.main(verbosity=2)
