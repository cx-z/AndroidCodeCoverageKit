"""Observed host entry and SDK form navigation for isolated device acceptance."""

import re


class HostCoverageConsole:
    """Keep host navigation separate from the disposable fixture's SDK UPLOAD controls."""

    def __init__(self, device):
        self.device = device

    def open(self, expected_origin):
        self.device.tap('代码覆盖率')
        self.device.wait(lambda: any(n.get('text') == '覆盖率网络验证'
                                    for n in self.device.ui().iter('node')))
        # A persisted user override must never redirect isolated fault tests to another service.
        source = self._find(lambda text: text.startswith('地址来源：'), towards_top=False)
        if source.get('text') != '地址来源：包内默认地址':
            raise AssertionError('restore the isolated package default before host acceptance')
        self._find(lambda text: text == expected_origin, towards_top=True)

    def upload(self):
        node = self._find(lambda text: text == '上传覆盖数据', towards_top=True)
        if node.get('enabled') != 'true':
            raise AssertionError('SDK coverage upload is disabled')
        left, top, right, bottom = self._bounds(node)
        self.device.call('shell', 'input', 'tap', str((left + right) // 2), str((top + bottom) // 2))

    def status(self):
        return self._find(lambda text: '运行状态：' in text, towards_top=False).get('text', '')

    def finished(self):
        # Match the current public state, not a previous batch mentioned in another message.
        return self.status().rsplit('运行状态：', 1)[-1].startswith('durable receipts:')

    def _find(self, predicate, towards_top):
        for attempt in range(9):
            nodes = [n for n in self.device.ui().iter('node') if n.get('package') == self.device.package]
            viewport = self._bounds(nodes[0]) if nodes else (0, 0, 0, 0)
            left, top, right, bottom = viewport
            if right <= left or bottom <= top:
                raise AssertionError('host console viewport is unavailable')
            matches = []
            for node in nodes:
                if not predicate(node.get('text', '')):
                    continue
                a, b, c, d = self._bounds(node)
                if c > a and d > b and left <= (a + c) // 2 < right and top <= (b + d) // 2 < bottom:
                    matches.append(node)
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise AssertionError('host console control is ambiguous')
            if attempt == 8:
                break
            x = (left + right) // 2
            high, low = top + (bottom - top) * 3 // 10, top + (bottom - top) * 8 // 10
            start, end = (high, low) if towards_top else (low, high)
            self.device.call('shell', 'input', 'swipe', str(x), str(start), str(x), str(end), '350')
        raise AssertionError('expected SDK console control is not visible')

    @staticmethod
    def _bounds(node):
        values = tuple(map(int, re.findall(r'\d+', node.get('bounds', ''))))
        if len(values) != 4:
            raise AssertionError('invalid observed UI bounds')
        return values
