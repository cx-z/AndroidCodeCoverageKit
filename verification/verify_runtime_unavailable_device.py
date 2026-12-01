"""Read actual missing/old-runtime Activity controls; require zero SDK exec objects."""

import argparse
import json
from pathlib import Path
import sys

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PLATFORM/'android_sdk/build_tool'))
from device_queue_matrix import Device
from coverage_android.identity import durable_json


def verify(args):
    evidence = {}
    for kind in ('missing','wrong'):
        device = Device(args.adb,args.device_context)
        device.package = 'coverage.fixture.unavailable.'+kind
        device.call('shell','am','force-stop',device.package)
        device.call('shell','am','start','-n',device.package+'/coverage.fixture.unavailable.MainActivity')
        device.tap('SDK STATUS')
        texts = [n.get('text','') for n in device.ui().iter('node')]
        state = next((t for t in texts if 'capture unavailable' in t.lower()),None)
        if not state:raise AssertionError('runtime unavailability is not explicit')
        expected = 'classnotfoundexception' if kind=='missing' else 'illegalstateexception'
        if expected not in state.lower():raise AssertionError('wrong runtime failure boundary')
        if any(v['payload'] is not None for v in device.queue().values()):raise AssertionError('unavailable runtime created fake exec')
        evidence[kind] = dict(status=state,sdk_payloads=0)
        print(kind,state,'SDK payloads=0',flush=True)
    durable_json(args.output,evidence)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb',type=Path,required=True)
    p.add_argument('--device-context',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    verify(p.parse_args())
