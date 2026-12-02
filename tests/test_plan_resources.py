from copy import deepcopy
import json
import unittest

from jsonschema import Draft202012Validator

from skill_trials.checks import Invalid, check_plan
from skill_trials.server import make_server


class PlanResources(unittest.IsolatedAsyncioTestCase):
    async def test_discover_schema_example_and_expected_error_shape(self):
        server = make_server()
        resources = {str(r.uri): r for r in await server.list_resources()}
        self.assertEqual(
            resources["skill-trials://formats/trial-plan-v1"].mime_type,
            "application/schema+json",
        )

        async def read(uri):
            contents = list(await server.read_resource(uri))
            return json.loads(contents[0].content)

        schema = await read("skill-trials://formats/trial-plan-v1")
        example = await read("skill-trials://examples/csv-preview")
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        check_plan(example)
        self.assertTrue(validator.is_valid(example))
        invalid = deepcopy(example)
        invalid["cases"][1]["expect"]["checks"][0]["path"] = "/rows"
        self.assertFalse(validator.is_valid(invalid))
        with self.assertRaisesRegex(Invalid, "pointer.*equals"):
            check_plan(invalid)
        example["cases"][0]["expect"] = {"rpc_error": -32602}
        self.assertTrue(validator.is_valid(example))
        check_plan(example)
