from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from research.finalize_resource_graph_unresolved_imports import _StreamingJSONReader


class StreamingJSONReaderBoundaryTests(unittest.TestCase):
    def _read_document(self, path: Path, chunk_size: int):
        reader = _StreamingJSONReader(path, chunk_size=chunk_size)
        try:
            reader.expect("{")
            result = {}
            while reader.peek() != "}":
                key = reader.read_value()
                reader.expect(":")
                value = reader.read_value()
                result[key] = value
                separator = reader.peek()
                if separator == ",":
                    reader.expect(",")
                elif separator != "}":
                    self.fail(f"unexpected top-level separator: {separator!r}")
            reader.expect("}")
            reader.finish()
            return result
        finally:
            reader.close()

    def test_object_ending_exactly_at_chunk_boundary_is_returned(self) -> None:
        # With chunk_size=15, the first edge object ends at byte 15. The next
        # byte is ']', so a parser that discards the decoded object and retries
        # on the next chunk fails with JSONDecodeError("Expecting value").
        payload = '{"e":[  {"k":1}]}'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "boundary.json"
            path.write_text(payload, encoding="utf-8")
            reader = _StreamingJSONReader(path, chunk_size=15)
            try:
                reader.expect("{")
                self.assertEqual(reader.read_value(), "e")
                reader.expect(":")
                reader.expect("[")
                self.assertEqual(reader.read_value(), {"k": 1})
                self.assertEqual(reader.peek(), "]")
                reader.expect("]")
                reader.expect("}")
                reader.finish()
            finally:
                reader.close()

    def test_number_continuing_across_chunk_boundary_is_joined(self) -> None:
        # The first chunk ends after "12"; the valid JSON number continues as
        # "345" in the next chunk and must be decoded as 12345, not 12.
        payload = '{"n":12345}'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "number-boundary.json"
            path.write_text(payload, encoding="utf-8")
            self.assertEqual(self._read_document(path, chunk_size=7), {"n": 12345})

    def test_full_document_with_multiple_chunk_boundaries(self) -> None:
        expected = {
            "profile": "stream-test",
            "edges": [
                {"source": "A", "target": "B", "index": 1},
                {"source": "B", "target": "C", "index": 2},
                {"source": "C", "target": "D", "index": 3},
            ],
            "count": 3,
        }
        payload = json.dumps(expected, separators=(",", ":"))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "multi-boundary.json"
            path.write_text(payload, encoding="utf-8")
            self.assertEqual(self._read_document(path, chunk_size=19), expected)


if __name__ == "__main__":
    unittest.main()
