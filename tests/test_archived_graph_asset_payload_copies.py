from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from research.inspect_archived_graph_asset_payload_copies import (
    _payload_signature,
    _signature_status,
)


class ArchivedAssetPayloadComparisonTests(unittest.TestCase):
    def test_signature_status_distinguishes_single_identical_and_divergent(self):
        a = ((0, "sha-a", 128), (1, "sha-b", 64))
        b = ((0, "sha-a", 128), (1, "sha-b", 64))
        c = ((0, "sha-a", 128), (1, "sha-c", 64))
        self.assertEqual(_signature_status([]), "absent")
        self.assertEqual(_signature_status([a]), "single_copy")
        self.assertEqual(_signature_status([a, b]), "identical")
        self.assertEqual(_signature_status([a, c]), "divergent")
        self.assertEqual(_payload_signature([
            {"index": 0, "uncompressed_sha256": "sha-a", "uncompressed_size": 128}
        ]), ((0, "sha-a", 128),))


if __name__ == "__main__":
    unittest.main()
