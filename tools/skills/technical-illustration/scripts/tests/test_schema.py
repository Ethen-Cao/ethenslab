"""The generator and runtime stay standard-library only. Extended editor checks are optional."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from schema import TARGET, schema

try:
    from jsonschema import Draft7Validator
except ImportError:
    Draft7Validator = None


class SchemaTests(unittest.TestCase):
    def test_current(self):
        self.assertEqual(json.loads(TARGET.read_text(encoding="utf-8")), schema())

    @unittest.skipUnless(Draft7Validator, "optional offline jsonschema validator not installed")
    def test_examples(self):
        document = schema()
        Draft7Validator.check_schema(document)
        validator = Draft7Validator(document)
        assets = TARGET.parent
        classic = [p for p in assets.glob("*.json") if p.name not in {"tokens.json", "schema.json"}]
        covered = set()
        for source in [*classic, *(assets / "examples").glob("*.json")]:
            with self.subTest(source=source.name):
                model = json.loads(source.read_text(encoding="utf-8"))
                covered.add(model.get("layout", "classic"))
                validator.validate(model)
                validator.validate({"$schema": "../schema.json", **model})
                self.assertFalse(validator.is_valid({**model, "unsupported": True}))
                del model["description"]
                self.assertFalse(validator.is_valid(model))
        self.assertEqual(covered, {item["$ref"].rsplit("/", 1)[-1] for item in document["oneOf"]})

    @unittest.skipUnless(Draft7Validator, "optional offline jsonschema validator not installed")
    def test_rejects_bad_structure(self):
        validator = Draft7Validator(schema())
        for name, path, value in [
            ("fanout", ("hub", "kind"), "mix"),
            ("aggregation", ("inputs", 0, "mono"), "yes"),
            ("pipeline", ("stages", 0, "unknown"), True),
            ("comparison", ("states",), []),
            ("layered", ("rows", 2, "nodes", 0, "kind"), "merge"),
            ("metrics", ("parts", 0, "value"), -1),
            ("paired", ("direction",), "unknown"),
            ("intervals", ("groups", 0, "lanes", 0, "spans"), []),
            ("tensor-references", ("targets", 0, "kind"), "switch"),
        ]:
            with self.subTest(source=name, path=path):
                source = TARGET.parent / "examples" / (name + ".json")
                model = target = json.loads(source.read_text(encoding="utf-8"))
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                self.assertFalse(validator.is_valid(model))
