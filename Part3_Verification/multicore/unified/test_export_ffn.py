"""Offline checks for the archived 16-token FFN cases."""
from pathlib import Path
import json
import shutil
import tempfile
import unittest

if __package__:
    from . import export_ffn as ffn
else:
    import export_ffn as ffn


VECTORS = Path(__file__).resolve().parent / "vectors"


class FFNFixtures(unittest.TestCase):
    def test_integer_recovery_and_operator_boundaries(self):
        first = ffn.verify(VECTORS / "ffn1")
        second = ffn.verify(VECTORS / "ffn2")
        self.assertEqual(first["files"]["input.hex"]["words"], 256)
        self.assertEqual(second["files"]["input.hex"]["words"], 1024)
        for meta in (first, second):
            self.assertEqual(meta["files"]["weight.hex"]["words"], 8192)
            self.assertEqual(meta["op"]["meta"]["sentence"], 130)
            self.assertEqual(meta["files"]["host.hex"] == meta["files"]["raw.hex"],
                             not meta["op"]["relu"])

    def test_first_lanes_and_signed_words(self):
        def head(name):
            return (VECTORS / "ffn1" / name).read_bytes().splitlines()[0]

        self.assertEqual(head("input.hex"), b"879b80b8")
        self.assertEqual(head("weight.hex"), b"e1bfe113")
        self.assertEqual(head("bias.hex"), b"00000008")
        self.assertEqual(head("raw.hex")[-8:], b"ffffffe5")  # -27
        self.assertEqual(head("host.hex")[-8:], b"00000000")

    def test_corruption_even_if_file_digest_is_replaced(self):
        with tempfile.TemporaryDirectory(dir=VECTORS.parent) as tmp:
            folder = Path(tmp) / "ffn1"
            shutil.copytree(VECTORS / "ffn1", folder)
            path = folder / "raw.hex"
            bad = path.read_bytes().replace(b"ffffffe5\n", b"ffffffe4\n", 1)
            path.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "digest"):
                ffn.verify(folder)
            header = folder / "manifest.json"
            meta = json.loads(header.read_bytes())
            meta["files"]["raw.hex"]["sha256"] = ffn.digest(bad)
            header.write_bytes(json.dumps(meta).encode("utf-8"))
            with self.assertRaisesRegex(ValueError, "Signed raw"):
                ffn.verify(folder)

    def test_original_digest_binds_operator_metadata(self):
        with tempfile.TemporaryDirectory(dir=VECTORS.parent) as tmp:
            folder = Path(tmp) / "ffn2"
            shutil.copytree(VECTORS / "ffn2", folder)
            header = folder / "manifest.json"
            meta = json.loads(header.read_bytes())
            meta["op"]["meta"]["sentence"] += 1
            header.write_bytes(json.dumps(meta).encode("utf-8"))
            with self.assertRaisesRegex(ValueError, "archived BERT case"):
                ffn.verify(folder)


if __name__ == "__main__":
    unittest.main()
