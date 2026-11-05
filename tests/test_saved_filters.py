from pathlib import Path
import tempfile
import unittest

from career.web import saved_filters as sf


class SavedFilterTests(unittest.TestCase):
    def test_save_overwrite_and_delete(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'f.json'
            sf.save('东京 IT', {'location': ['东京'], 'industry': ['IT'], 'unknown': 'x', 'run_ids': '3'}, path)
            items = sf.save('不要SPI', {'exclude': ['SPI/网测'], 'keyword': ' Python '}, path)
            self.assertEqual([x['name'] for x in items], ['不要SPI', '东京 IT'])
            self.assertEqual(items[0]['filters']['keyword'], 'Python')
            self.assertNotIn('unknown', items[1]['filters'])
            items = sf.save('东京 IT', {'location': ['神奈川']}, path)  # 同名覆盖，排到最前
            self.assertEqual([(x['name'], x['filters']['location']) for x in items], [('东京 IT', ['神奈川']), ('不要SPI', [])])
            self.assertEqual([x['name'] for x in sf.delete('不要SPI', path)], ['东京 IT'])
            with self.assertRaises(LookupError):
                sf.delete('不要SPI', path)
            with self.assertRaises(ValueError):
                sf.save('空', {'location': []}, path)
            with self.assertRaises(ValueError):
                sf.save(' ', {'location': ['东京']}, path)


if __name__ == '__main__':
    unittest.main()
