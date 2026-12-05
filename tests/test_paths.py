"""Contract for paths.read_text_file: a reference file must always open.

The old loader assumed UTF-8, so a GBK file produced by a Chinese Windows editor
raised UnicodeDecodeError and left the app with no text A at all. These cases
pin the encoding ladder and the BOM handling, without importing Qt.
"""

import tempfile
import unittest
from pathlib import Path

from paths import read_text_file

SAMPLE = "中文参考文本：快速棕色狐狸跳过懒狗。"


class ReadTextFileTests(unittest.TestCase):
    """Every common Windows/Linux encoding decodes to the same text."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, name: str, data: bytes) -> str:
        path = self.root / name
        path.write_bytes(data)
        return str(path)

    def test_plain_utf8(self):
        path = self.write("utf8.txt", SAMPLE.encode("utf-8"))
        self.assertEqual(read_text_file(path), SAMPLE)

    def test_utf8_bom_is_stripped(self):
        path = self.write("bom.txt", SAMPLE.encode("utf-8-sig"))
        self.assertEqual(read_text_file(path), SAMPLE)

    def test_gb18030_is_accepted(self):
        path = self.write("gbk.txt", SAMPLE.encode("gb18030"))
        self.assertEqual(read_text_file(path), SAMPLE)

    def test_utf16_with_bom_is_accepted(self):
        path = self.write("utf16.txt", SAMPLE.encode("utf-16"))
        self.assertEqual(read_text_file(path), SAMPLE)

    def test_undecodable_bytes_still_return_text(self):
        # 0x80 is not a valid lead byte in UTF-8 or GB18030; the lossy final
        # pass must keep the file loadable instead of raising.
        path = self.write("binary.txt", b"ok\x80\xffend")
        text = read_text_file(path)
        self.assertIsInstance(text, str)
        self.assertIn("ok", text)


if __name__ == "__main__":
    unittest.main()
