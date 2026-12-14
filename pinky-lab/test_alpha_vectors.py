"""PINKY_WIP Alpha 0.2: the saved reference vectors (alpha/vectors) still match the code (C# port reference)."""
import json
import unittest

import alpha_settings as AS
import alpha_vectors as V
from test_alpha_session import Base


class TestVectors(unittest.TestCase):
    def test_calibration_and_bend(self):
        lines = []
        self.assertEqual(V.check(lines.append), 0, lines)


class TestSettingsVectors(Base):
    def test_settings_examples(self):
        doc = json.loads((V.DIR / "settings_v1.json").read_text(encoding="utf8"))
        self.assertEqual(doc["schema"], AS.SCHEMA)
        for case in doc["cases"]:
            self.path.write_text(json.dumps(case["file"]), encoding="utf8")
            self.connect()
            self.advance()
            active = {f"{h}|{f}" for h, f in self.session.command()}
            self.assertEqual(active, set(case["active"]), case["name"])
            for key, base in case.get("base", {}).items():
                self.assertEqual(self.session.base_of(*key.split("|"))[0], base, case["name"])
            self.session.close()


if __name__ == "__main__":
    unittest.main()
