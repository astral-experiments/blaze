"""The selector's main commit and the PR's diff base can be different."""
import hashlib
import io
import json
import os
import unittest
import zipfile
from unittest.mock import patch

import luna_pr


class Selection(unittest.TestCase):
    def read(self, base_ref, base, producer, /, **changes):
        expected = dict(run=123, pr=7, head="a" * 40, base_ref=base_ref, base=base)
        plan = dict(rationale="test", suites=[])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("selection.json", json.dumps({**expected, **changes, "plan": plan}))
        data = buf.getvalue()
        artifact = dict(id=10, workflow_run={"id": 42}, size_in_bytes=len(data),
                        digest="sha256:" + hashlib.sha256(data).hexdigest())
        run = dict(path=".github/workflows/luna.yml", event="workflow_run", head_branch="main",
                   head_sha=producer, repository={"id": 1}, head_repository={"id": 1},
                   status="completed", conclusion="success")
        responses = {
            "git/ref/heads/main": json.dumps({"object": {"sha": "b" * 40}}),
            "actions/runs/42": json.dumps(run),
            "actions/artifacts/10/zip": data,
        }
        with patch.dict(os.environ, GITHUB_REPOSITORY_ID="1"), \
                patch.object(luna_pr, "api", side_effect=responses.__getitem__):
            self.assertEqual(json.loads(luna_pr.read_selection(artifact, expected)), plan)

    def test_main_and_stacked_pr(self):
        self.read("main", "b" * 40, "b" * 40)
        self.read("topic/stack", "c" * 40, "b" * 40)

    def test_reject_stack_base_as_producer(self):
        with self.assertRaisesRegex(ValueError, "unexpected producer"):
            self.read("topic/stack", "c" * 40, "c" * 40)

    def test_reject_stale_or_retargeted_selection(self):
        for changes in ({"head": "d" * 40}, {"base": "d" * 40}, {"base_ref": "other"}, {"run": 456}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "does not match"):
                self.read("topic/stack", "c" * 40, "b" * 40, **changes)
