"""Static regression checks for the scoped CSS-only phase 3."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CSS = (ROOT / 'static' / 'esi-visual-theme.css').read_text(encoding='utf-8')
ADD = CSS.split('/* === ESI AUDIT PHASE 3A', 1)[1]
ADD = '/* === ESI AUDIT PHASE 3A' + ADD
ADD = re.sub(r'/\*.*?\*/', '', ADD, flags=re.S).strip()

class VisualPhase3(unittest.TestCase):
    def test_scoped_screen_only(self):
        self.assertTrue(ADD.startswith('@media screen {'))
        self.assertEqual(ADD.count('{'), ADD.count('}'))
        self.assertEqual(ADD.count('('), ADD.count(')'))
        self.assertEqual(ADD.count('['), ADD.count(']'))
        for match in re.finditer(r'([^{}]+)\{([^{}]*)\}', ADD):
            selector, body = match.groups()
            self.assertIn('html[data-esi-shell]', selector)
            self.assertIn('data-esi-page=', selector)
            self.assertNotRegex(selector, r'/agent-pymo|trello|/operateur|/client-pymo')
            self.assertNotRegex(body, r'(?:^|;)\s*(?:display|visibility|position|overflow|overflow-x|overflow-y|pointer-events|content|z-index|grid-template[^:]*|height|width|transform)\s*:')
    def test_articles_keep_table_geometry(self):
        rules = [(sel, body) for sel, body in re.findall(r'([^{}]+)\{([^{}]*)\}', ADD)
                 if '[data-esi-page="/articles"]' in sel]
        self.assertEqual(len(rules), 4)  # token definitions + three cosmetic rules
        for selector, body in rules[1:]:
            self.assertNotRegex(selector, r'\b(?:table|thead|tbody|td|th|tablewrap|article-sort-btn)\b')
            self.assertNotRegex(body, r'(?:^|;)\s*(?:padding[^:]*|margin[^:]*|font-size|line-height|min-height|max-height|min-width|max-width|border-width|gap|border-radius)\s*:')
    def test_status_badges_keep_colors(self):
        for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', ADD):
            if '.badge' in selector:
                self.assertNotRegex(body, r'(?:^|;)\s*(?:background[^:]*|color|border-color)\s*:')
            if '.report' in selector and 'data-esi-page="/constats' in selector:
                self.assertNotRegex(body, r'(?:^|;)\s*(?:background[^:]*|color|border-color)\s*:')

if __name__ == '__main__':
    unittest.main()
