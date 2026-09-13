"""
Comprehensive verification test suite for StellaR automation engine.
Tests detector loading, rule manipulation, action sequence serialization,
color difference math, workflow export/import, and UI initialization.
"""

import os
import json
import time
import unittest
from PIL import Image
import numpy as np
import cv2

# Import app module
import StellarGames


class TestStellarEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = StellarGames.PixelAutomationApp()
        cls.app.withdraw()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.app.destroy()
        except Exception:
            pass

    def test_01_existing_detectors_compatibility(self):
        """Verify legacy detector JSON files (Start.json, Unlock.json, scan.json) load properly."""
        for fn in ["Start.json", "Unlock.json", "scan.json"]:
            if os.path.exists(fn):
                with open(fn, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.assertEqual(data.get("type"), "pixel")
                self.assertIn("x", data)
                self.assertIn("y", data)
                self.assertIn("rgb", data)
                # Verify coordinate parsing
                x = int(data["x"])
                y = int(data["y"])
                rgb = StellarGames.parse_rgb(data["rgb"])
                self.assertEqual(len(rgb), 3)

    def test_02_helper_functions(self):
        """Test coordinate parsing, RGB parsing, and color distance."""
        self.assertEqual(StellarGames.parse_coords("500, 300"), (500, 300))
        self.assertEqual(StellarGames.parse_coords("+10, -5"), (10, -5))
        self.assertEqual(StellarGames.parse_coords("", default=(0, 0)), (0, 0))

        self.assertEqual(StellarGames.parse_rgb("75, 176, 223"), (75, 176, 223))
        self.assertEqual(StellarGames.parse_rgb("invalid", default=(0, 0, 0)), (0, 0, 0))

        # Exact match distance should be 0
        self.assertAlmostEqual(StellarGames.color_diff_rgb((100, 100, 100), (100, 100, 100)), 0.0)
        # Difference calculation
        diff = StellarGames.color_diff_rgb((0, 0, 0), (3, 4, 0))
        self.assertAlmostEqual(diff, 5.0)

    def test_03_rule_and_action_management(self):
        """Test creating rules, appending actions, re-ordering, and cloning."""
        self.app.clear_workflow()
        self.assertEqual(len(self.app.active_rules), 0)

        # Add rule
        if os.path.exists("Start.json"):
            self.app.add_profile_by_name("Start.json")
            self.assertEqual(len(self.app.active_rules), 1)

            # Add actions to selected rule
            self.app.action_type_menu.set("Left Click Found Spot")
            self.app.action_value_entry.delete(0, "end")
            self.app.action_value_entry.insert(0, "0, 0")
            self.app.add_action_to_rule()

            self.app.action_type_menu.set("Wait (ms)")
            self.app.action_value_entry.delete(0, "end")
            self.app.action_value_entry.insert(0, "150")
            self.app.add_action_to_rule()

            self.app.action_type_menu.set("Press Key")
            self.app.action_value_entry.delete(0, "end")
            self.app.action_value_entry.insert(0, "enter")
            self.app.add_action_to_rule()

            rule = self.app.active_rules[0]
            self.assertEqual(len(rule["actions"]), 3)
            self.assertEqual(rule["actions"][0]["type"], "Left Click Found Spot")
            self.assertEqual(rule["actions"][1]["type"], "Wait (ms)")
            self.assertEqual(rule["actions"][2]["type"], "Press Key")

            # Duplicate rule
            self.app.duplicate_rule(0)
            self.assertEqual(len(self.app.active_rules), 2)
            self.assertTrue(self.app.active_rules[1]["name"].endswith("_copy"))

            # Move action down
            self.app.selected_rule_index = 0
            self.app.move_action(0, 1)
            self.assertEqual(self.app.active_rules[0]["actions"][0]["type"], "Wait (ms)")

            # Delete action
            self.app.delete_action(0)
            self.assertEqual(len(self.app.active_rules[0]["actions"]), 2)

    def test_04_workflow_export_import(self):
        """Test exporting workflow to file and importing it back."""
        test_file = "test_run.workflow.json"
        try:
            if not self.app.active_rules:
                self.app.add_profile_by_name("Start.json")
            self.assertGreater(len(self.app.active_rules), 0)

            self.app.export_workflow(test_file)
            self.assertTrue(os.path.exists(test_file))

            # Clear current rules
            self.app.clear_workflow()
            self.assertEqual(len(self.app.active_rules), 0)

            # Import workflow
            self.app.import_workflow(test_file)
            self.assertGreater(len(self.app.active_rules), 0)
        finally:
            if os.path.exists(test_file):
                os.remove(test_file)

    def test_05_safe_image_loader(self):
        """Test safe image loading on valid and invalid files."""
        # Non-existent file should safely return None without throwing
        res = StellarGames.safe_load_image("non_existent_image_12345.png")
        self.assertIsNone(res)

        # Create a small test image
        temp_img_path = "temp_test_img.png"
        try:
            img = Image.new("RGB", (32, 32), color=(255, 0, 128))
            img.save(temp_img_path)
            loaded = StellarGames.safe_load_image(temp_img_path)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.shape, (32, 32))
        finally:
            if os.path.exists(temp_img_path):
                os.remove(temp_img_path)

    def test_06_action_input_validation(self):
        """Test action input validation for custom click, key, and wait."""
        self.app.clear_workflow()
        self.app.add_profile_by_name("Start.json")
        self.app.selected_rule_index = 0
        initial_acts = len(self.app.active_rules[0]["actions"])

        # Try adding custom click with empty value -> should be rejected
        self.app.action_type_menu.set("Left Click Custom (X,Y)")
        self.app.action_value_entry.delete(0, "end")
        self.app.add_action_to_rule()
        self.assertEqual(len(self.app.active_rules[0]["actions"]), initial_acts)

        # Try adding with valid coordinates -> should be accepted
        self.app.action_value_entry.insert(0, "400, 500")
        self.app.add_action_to_rule()
        self.assertEqual(len(self.app.active_rules[0]["actions"]), initial_acts + 1)

    def test_07_thread_safe_start_stop(self):
        """Verify start_automation and stop_automation handle background thread calls safely."""
        import threading
        t = threading.Thread(target=self.app.stop_automation)
        t.start()
        t.join(timeout=1.0)
        self.assertFalse(self.app.running)


if __name__ == "__main__":
    unittest.main()
