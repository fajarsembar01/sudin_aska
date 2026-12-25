import unittest

from dashboard.toa.formatting import format_stimulus


class ToaStimulusFormattingTests(unittest.TestCase):
    def test_rich_stimulus_renders_allowed_markup(self):
        value = '<!--toa-rich--><div style="text-align:center;font-size:16px"><b>Judul</b><br>Isi</div>'
        result = str(format_stimulus(value))
        self.assertIn('<div style="text-align:center;font-size:16px">', result)
        self.assertIn('<b>Judul</b><br>Isi', result)
        self.assertNotIn('<!--toa-rich-->', result)

    def test_rich_stimulus_strips_unsafe_content(self):
        value = '<!--toa-rich--><div style="background:url(javascript:alert(1))" onclick="bad()">A</div><script>bad()</script>'
        result = str(format_stimulus(value))
        self.assertIn('>A</div>', result)
        self.assertNotIn('javascript:', result)
        self.assertNotIn('onclick', result)
        self.assertNotIn('script', result)

    def test_plain_text_is_escaped(self):
        result = str(format_stimulus('<b>Plain</b>\nNext'))
        self.assertEqual(result, '&lt;b&gt;Plain&lt;/b&gt;<br>Next')


if __name__ == '__main__':
    unittest.main()
