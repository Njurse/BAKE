#!/usr/bin/env python3
"""display_name: bank.json schema, the LUMP_DISPLAY_NAMES body, and the importer list."""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))

import bankjson
import displaynames
import exportd2
from test_bankjson import BankFixture


class SchemaTests(BankFixture):
    def test_old_bank_loads_with_no_labels(self):
        bank = bankjson.load(self.write(self.declare()))
        self.assertEqual(bank.display_name, "")
        self.assertEqual(bank.cars["car1"].display_name, "")

    def test_labels_load(self):
        bank = bankjson.load(self.write(self.declare(
            car=self.car(display_name="Tiger GT"), display_name="My Pack")))
        self.assertEqual(bank.display_name, "My Pack")
        self.assertEqual(bank.cars["car1"].display_name, "Tiger GT")

    def test_bad_labels_are_refused(self):
        for bad in ("", 5, "x" * 40, "caf\u00e9"):
            with self.assertRaises(bankjson.BankError):
                bankjson.load(self.write(self.declare(display_name=bad)))
            with self.assertRaises(bankjson.BankError):
                bankjson.load(self.write(self.declare(car=self.car(display_name=bad))))


class LumpTests(unittest.TestCase):
    def test_none_without_labels(self):
        self.assertIsNone(exportd2.build_display_body({}))
        self.assertIsNone(exportd2.build_display_body(
            {"display_names": {"pack": "", "cars": {}}}))

    def test_round_trip(self):
        m = {"display_names": {"pack": "My Pack", "cars": {"3": "Tiger", "1": "Cub"}}}
        body = exportd2.build_display_body(m)
        self.assertEqual(exportd2.parse_display_body(body),
                         ("My Pack", {1: "Cub", 3: "Tiger"}))
        self.assertEqual(body, b"My Pack\0\0Cub\0\0Tiger\0")

    def test_car_only(self):
        body = exportd2.build_display_body({"display_names": {"pack": "", "cars": {"0": "A"}}})
        self.assertEqual(exportd2.parse_display_body(body), ("", {0: "A"}))


class ImporterListTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dn-")
        self.list = os.path.join(self.tmp, "names.json")
        self.old = displaynames.DEFAULT_PATH
        displaynames.DEFAULT_PATH = self.list
        self.addCleanup(setattr, displaynames, "DEFAULT_PATH", self.old)

    def put(self, doc):
        with open(self.list, "w") as f:
            json.dump(doc, f)

    def test_sections(self):
        self.assertEqual(displaynames.section_for("driver2", "HAVANA"), "driver2")
        self.assertEqual(displaynames.section_for("driver1", "MIAMI"), "driver1")
        self.assertEqual(displaynames.section_for("driver1", "BETAMIAMI"), "driver1_beta")

    def test_label_equal_to_name_or_empty_writes_nothing(self):
        self.put({"driver2": {"HAVANA": {"pack": "HAVANA", "cars": {"2": ""}}}})
        self.assertEqual(displaynames.lookup("driver2", "havana"), ("", {}))
        self.assertEqual(displaynames.lookup("driver2", "NOPE"), ("", {}))

    def test_the_shipped_list_changes_nothing(self):
        displaynames.DEFAULT_PATH = self.old
        for sect, banks in displaynames.load().items():
            if sect.startswith("_"):
                continue
            for name in banks:
                self.assertEqual(displaynames.lookup(sect, name), ("", {}), name)

    def _export(self, city, kind):
        cars = [{"id": "%s_model1" % city, "model": 1, "sets": [],
                 "variants": {"clean": {"obj": "cars/x/x.obj"}}}]
        os.makedirs(os.path.join(self.tmp, "cars", cars[0]["id"]), exist_ok=True)
        exportd2.write_bank_json(self.tmp, city, cars, set(),
                                 [{"slot": 1, "car": cars[0]["id"]}], city + ".LEV",
                                 source=kind)
        doc = json.load(open(os.path.join(self.tmp, "bank.json")))
        car = json.load(open(os.path.join(self.tmp, "cars", cars[0]["id"], "handling.json")))
        return doc["declare"], car

    def test_list_flows_into_bank_json(self):
        self.put({"driver2": {"HAVANA": {"pack": "Havana Pack", "cars": {"1": "Cop Car"}}},
                  "driver1_beta": {"BETAMIAMI": {"pack": "Beta", "cars": {"1": "Buick"}}}})
        decl, car = self._export("HAVANA", "driver2")
        self.assertEqual((decl["display_name"], car["display_name"]), ("Havana Pack", "Cop Car"))
        decl, car = self._export("BETAMIAMI", "driver1")
        self.assertEqual((decl["display_name"], car["display_name"]), ("Beta", "Buick"))

    def test_unlisted_bank_is_unchanged(self):
        self.put({})
        decl, car = self._export("VEGAS", "driver2")
        self.assertNotIn("display_name", decl)
        self.assertNotIn("display_name", car)


if __name__ == "__main__":
    unittest.main()
