import tempfile
import unittest

from career.web import wallpaper as wp


class WallpaperTests(unittest.TestCase):
    def test_settings_image_and_validation(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(wp.load(root), {**wp.DEFAULTS, 'has_image': False})
            first = wp.save_image('a.png', b'png-bytes', root)
            self.assertTrue(first['has_image'])
            second = wp.save_image('b.JPG', b'jpg-bytes', root)  # 替换：只留一张，stamp 变化
            self.assertEqual(wp.image_path(root).name, 'image.jpg')
            self.assertEqual(second['stamp'], first['stamp'] + 1)
            values = {'enabled': True, 'size_mode': 'custom', 'width': '30', 'unit': 'vw', 'x': 100, 'y': 0,
                      'opacity': 15, 'repeat': False}
            saved = wp.save(values, root)
            self.assertEqual((saved['width'], saved['x'], saved['panel_opacity'], saved['stamp']), (30.0, 100.0, 100.0, second['stamp']))
            for bad in ({'opacity': 0}, {'panel_opacity': 20}, {'x': 120}, {'size_mode': 'fill'}, {'unit': 'em'}, {'width': 'abc'}):
                with self.assertRaises(ValueError):
                    wp.clean({**values, **bad})
            with self.assertRaises(ValueError):
                wp.save_image('x.svg', b'<svg/>', root)
            self.assertFalse(wp.delete(root)['has_image'])


if __name__ == '__main__':
    unittest.main()
