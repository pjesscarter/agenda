"""The Alternate look must leave the Classic look untouched.

static/alternate.css is always loaded, so every rule in it has to be scoped
to :root[data-look="alternate"]. The one exception hides the Alternate icon
that index.html adds beside the Classic one.
"""

import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
SCOPE = ':root[data-look="alternate"]'
UNSCOPED_ALLOWED = {".look-icon-alternate"}


def _selectors(css):
    """Yield each selector in each rule, skipping at-rule preludes."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for prelude in re.findall(r"([^{}]+)\{", css):
        prelude = prelude.strip()
        if prelude.startswith("@"):
            continue
        depth, start = 0, 0
        for i, ch in enumerate(prelude):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                yield prelude[start:i].strip()
                start = i + 1
        yield prelude[start:].strip()


class AlternateLookTests(unittest.TestCase):
    def test_every_rule_is_scoped(self):
        css = (STATIC / "alternate.css").read_text()
        selectors = list(_selectors(css))
        self.assertTrue(selectors)
        for sel in selectors:
            if sel in UNSCOPED_ALLOWED:
                continue
            self.assertTrue(sel.startswith(SCOPE), f"unscoped selector: {sel}")

    def test_classic_is_the_default(self):
        html = (STATIC / "index.html").read_text()
        self.assertIn('href="/static/alternate.css"', html)
        # Only an explicit saved choice turns it on; anything else is Classic.
        self.assertIn("__s.look==='alternate'", html)
        self.assertIn("look = local.look === 'alternate' ? 'alternate' : 'classic';", html)


if __name__ == "__main__":
    unittest.main()
