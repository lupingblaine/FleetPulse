import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from langgraph.types import Command
from streamlit.testing.v1 import AppTest

from diagnostics import build_agent
from fleet import advance, alerts, connect, fleet, health, history


class Rules(unittest.TestCase):
    def test_soc_boundaries(self):
        for soc, level in [(0, "Critical"), (9.9, "Critical"), (10, "Warning"),
                           (19.9, "Warning"), (20, "Healthy"), (100, "Healthy")]:
            with self.subTest(soc=soc):
                self.assertEqual(health(dict(soc=soc, temp=25, fault="")), level)

    def test_temperature_boundaries(self):
        for temp, level in [(44.9, "Healthy"), (45, "Warning"),
                            (54.9, "Warning"), (55, "Critical")]:
            with self.subTest(temp=temp):
                self.assertEqual(health(dict(soc=90, temp=temp, fault="")), level)

    def test_codes(self):
        for code in ["T204", "C303", "unknown", "B101"]:
            self.assertEqual(health(dict(soc=80, temp=25, fault=code)),
                             "Critical" if code == "B101" else "Warning")

    def test_multiple_alerts(self):
        row = dict(soc=15, temp=55, fault="C303")
        self.assertEqual(health(row), "Critical")
        self.assertEqual(len(alerts(row)), 3)


class Demo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)

    def count(self):
        return self.db.execute("SELECT count(*) FROM orders").fetchone()[0]

    def test_simulation(self):
        rows = fleet(self.db)
        self.assertEqual(len(rows), 20)
        self.assertEqual(sum(health(r) == "Healthy" for r in rows), 15)
        self.assertEqual(sum(len(alerts(r)) for r in rows), 6)
        advance(self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM readings").fetchone()[0], 980)
        self.assertEqual(history(self.db, "ET-007")[0]["step"], 1)

    def test_review_gate(self):
        agent = build_agent(self.path)
        for idx, decision in enumerate([False, "yes", True, True]):
            config = {"configurable": {"thread_id": str(idx)}}
            result = agent.invoke({"trailer": "ET-007"}, config)
            self.assertTrue(result["__interrupt__"])
            self.assertIn("C303", result["report"])
            self.assertIn("T204", result["report"])
            self.assertEqual(self.count(), int(idx == 3))
            agent.invoke(Command(resume=decision), config)
            self.assertEqual(self.count(), int(idx >= 2))

    def test_dashboard(self):
        with patch.dict(os.environ, FLEET_DB=str(self.path)):
            app = AppTest.from_file("../app.py", default_timeout=20).run()
            self.assertFalse(app.exception)
            app.selectbox[0].select("Critical").run()
            self.assertFalse(app.exception)
            app.query_params["trailer"] = "ET-007"
            app.run()
            self.assertFalse(app.exception)
            app.button[0].click().run()
            self.assertEqual(self.count(), 0)
            app.button[2].click().run()
            self.assertEqual(self.count(), 0)
            app.button[0].click().run()
            app.button[1].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(self.count(), 1)


if __name__ == "__main__":
    unittest.main()
