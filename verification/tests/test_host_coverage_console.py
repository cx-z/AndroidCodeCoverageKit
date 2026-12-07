"""Navigation regression checks without operating a device or service."""

from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from host_coverage_console import HostCoverageConsole


class HostConsoleTest(unittest.TestCase):
    class Device:
        package = 'fixture.host'

        def __init__(self):
            self.opened = False
            self.at_bottom = False
            self.uploads = 0
            self.source = '地址来源：包内默认地址'
            self.origin = 'http://127.0.0.1:8765'
            self.message = '等待验证\n\n运行状态：snapshot durable; not uploaded'

        def tap(self, text):
            if text != '代码覆盖率':
                raise AssertionError('obsolete host control')
            self.opened = True

        def wait(self, check):
            if not check():
                raise AssertionError('unexpected navigation failure')

        def ui(self):
            root = ET.Element('hierarchy')
            window = ET.SubElement(root, 'node', package=self.package, bounds='[0,0][1080,1920]')
            if self.opened:
                ET.SubElement(window, 'node', package=self.package, text='覆盖率网络验证', bounds='[0,0][1080,120]')
                text = self.message if self.at_bottom else '上传覆盖数据'
                ET.SubElement(window, 'node', package=self.package, text=text,
                              enabled='true', bounds='[20,500][1000,800]')
                if not self.at_bottom:
                    ET.SubElement(window, 'node', package=self.package, text=self.origin, bounds='[20,1000][1000,1100]')
                    ET.SubElement(window, 'node', package=self.package, text=self.source, bounds='[20,1100][1000,1200]')
            return root

        def call(self, *args):
            if args[:3] == ('shell', 'input', 'swipe'):
                self.at_bottom = int(args[4]) > int(args[6])
            elif args[:3] == ('shell', 'input', 'tap'):
                if self.at_bottom:
                    raise AssertionError('tapped results instead of upload')
                self.uploads += 1
            else:
                raise AssertionError('unexpected device operation')

    def test_entry_upload_and_results_work_across_scroll_positions(self):
        device = self.Device()
        console = HostCoverageConsole(device)
        console.open(device.origin)
        self.assertIn('snapshot durable', console.status())
        console.upload()
        self.assertEqual(device.uploads, 1)
        device.message = '覆盖数据上传结束\n\n运行状态：durable receipts: 2; retained failures: 0'
        self.assertTrue(console.finished())
        console.upload()
        self.assertEqual(device.uploads, 2)

    def test_previous_batch_mentioned_in_status_is_not_current_completion(self):
        device = self.Device()
        console = HostCoverageConsole(device)
        console.open(device.origin)
        device.message = '正在刷新\n\n运行状态：snapshot durable; durable receipts: 2; retained failures: 0'
        self.assertFalse(console.finished())

    def test_override_is_rejected_before_isolated_upload(self):
        device = self.Device()
        device.source = '地址来源：用户覆盖地址'
        with self.assertRaisesRegex(AssertionError, 'restore the isolated package default'):
            HostCoverageConsole(device).open(device.origin)
        self.assertEqual(device.uploads, 0)


if __name__ == '__main__':
    unittest.main()
