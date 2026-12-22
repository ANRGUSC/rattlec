import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rattlec.contract_map import contract_map, validate_map


class ContractMapTest(unittest.TestCase):
    def test_keep_erased_source_and_preview_plan_separate(self):
        with TemporaryDirectory() as tmp:
            src, mir = Path(tmp)/'sample.rt', Path(tmp)/'crate.rtb'
            src.write_bytes(Path('examples/increment.rt').read_bytes())
            mir.write_bytes(b'opaque')
            report = json.loads(json.dumps(contract_map(src, mir)))
            validate_map(src, mir, report)
            self.assertFalse(report['artifact_instrumented'])
            self.assertEqual(report['sites'][0]['clauses'][0]['text'], 'n < 255')
            self.assertEqual(sum(row['status'] == 'runtime' for row in report['preview_plan']), 3)
            for file in [src, mir]:
                before = file.read_bytes()
                file.write_bytes(before + b' ')
                with self.assertRaises(ValueError):
                    validate_map(src, mir, report)
                file.write_bytes(before)
            report['sites'].clear()
            with self.assertRaises(ValueError):
                validate_map(src, mir, report)
