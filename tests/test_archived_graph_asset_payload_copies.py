from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from research.inspect_archived_graph_asset_payload_copies import (
    _cross_family_status,
    _pair_status,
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

    def test_pair_status_hashes_json_list_signatures_as_tuples(self):
        copies = [
            {"bundle_family": "GT-R source pair", "payload_signature": [[0, "sha-a", 128]]},
            {"bundle_family": "GT-R source pair", "payload_signature": [[0, "sha-a", 128]]},
            {"bundle_family": "Skyline archived pair", "payload_signature": [[0, "sha-a", 128]]},
        ]
        self.assertEqual(_pair_status(copies, "GT-R source pair"), "identical")
        self.assertEqual(_pair_status(copies, "Skyline archived pair"), "single_copy")
        copies[-1]["payload_signature"] = [[0, "sha-b", 128]]
        self.assertEqual(_pair_status(copies, "Skyline archived pair"), "single_copy")
    def test_cross_family_comparison_works_for_single_copies_and_variants(self):
        copies = [
            {"bundle_family": "GT-R source pair", "bundle_variant": "HI",
             "payload_signature": [[0, "sha-a", 128]]},
            {"bundle_family": "Skyline archived pair", "bundle_variant": "HI",
             "payload_signature": [[0, "sha-b", 128]]},
            {"bundle_family": "Skyline archived pair", "bundle_variant": "LO",
             "payload_signature": [[0, "sha-b", 128]]},
        ]
        self.assertEqual(_cross_family_status(copies, "payload_signature"), "divergent")
        self.assertEqual(
            _cross_family_status(copies, "payload_signature", variant="HI"),
            "divergent",
        )
        self.assertEqual(
            _cross_family_status(copies, "payload_signature", variant="LO"),
            "not_comparable",
        )
        self.assertEqual(
            _cross_family_status(copies[:1], "payload_signature"),
            "not_comparable",
        )



if __name__ == "__main__":
    unittest.main()
