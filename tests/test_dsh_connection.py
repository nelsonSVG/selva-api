import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import connect_agents


class DshConnectionTests(unittest.TestCase):
    def test_provider_is_nested_and_repeated_sync_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            profile = home / '.dsh/profiles/desktop/cordis.patch.yml'
            profile.parent.mkdir(parents=True)
            profile.write_text('- config:\n    selva:\n      displayName: Old\n      models:\n        - id: old\n    providers:\n      existing:\n        displayName: Existing\n')
            entries = [{'id': 'sample/model', 'name': 'Sample', 'context': 1000}]
            with patch.object(connect_agents, 'HOME', home):
                connect_agents.dsh(entries, 'synthetic-key')
                first = profile.read_text()
                connect_agents.dsh(entries, 'synthetic-key')
                self.assertEqual(first, profile.read_text())
            self.assertNotIn('\n    selva:', first)
            self.assertIn('\n    providers:\n      selva:\n', first)
            self.assertIn('\n      existing:\n        displayName: Existing', first)


if __name__ == '__main__':
    unittest.main()
