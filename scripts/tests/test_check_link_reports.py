"""Routed audit receipts are registered only after successful vendor checks."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts import check_link_reports as audit


class ReportAuditTests(unittest.TestCase):
    def test_register_and_invalidate_report_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            linked = Path(temp).resolve()
            checkpoint = linked / 'temp/link/vivado/vpl/prj/prj.runs/impl_1/level0_wrapper_routed.dcp'
            checkpoint.parent.mkdir(parents=True)
            checkpoint.write_bytes(b'routed')
            binary = linked / 'fpga_kernel.xclbin'
            binary.write_bytes(b'xclbin')
            receipt = linked / 'build.json'
            receipt.write_text(json.dumps(dict(target='hw', platform={'tool_release': '2022.2'},
                xclbin_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())))
            def run(command, **kwargs):
                if command[0] == 'xclbinutil':
                    kwargs['stdout'].write('checked xclbin information')
                else:
                    self.assertEqual(command[-3:], [str(checkpoint), str(linked / 'timing'), '10'])
                    self.assertIn(str(audit.ROOT / 'fpga/tcl/check_implementation.tcl'), command)
                    for name in audit.REPORTS[:3]:
                        (linked / 'timing' / name).write_text('checked ' + name)
            with patch.object(audit.subprocess, 'run', side_effect=run):
                audit.check(linked, 'vivado', 'xclbinutil', 10)
            hashes = json.loads(receipt.read_text())['implementation_reports_sha256']
            self.assertEqual(set(hashes), set(audit.REPORTS))
            for name in hashes:
                self.assertEqual(hashes[name], hashlib.sha256((linked / 'timing' / name).read_bytes()).hexdigest())
            with patch.object(audit.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'vivado')):
                with self.assertRaises(subprocess.CalledProcessError):
                    audit.check(linked, 'vivado', 'xclbinutil', 10)
            self.assertNotIn('implementation_reports_sha256', json.loads(receipt.read_text()))
