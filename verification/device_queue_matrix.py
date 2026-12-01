"""Actual SDK fault controls on the disposable coverage.fixture.p2 application.

Preserves every old Build object. Requests originate only from the observed SDK
upload button. HTTP faults are applied after the isolated server's real commit.
No production SDK hooks, business accounts or modified execution data are used.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import time
import uuid
import xml.etree.ElementTree as ET
from coverage_android.identity import durable_json


class Device:
    """One controller owns the authorized fixture's adb operations and private snapshots."""
    package = 'coverage.fixture.p2'

    def __init__(self,adb,output):
        self.adb,self.output = str(adb),output
        self.ready = json.loads((output/'ready.json').read_bytes())
        self.build = self.ready['build_id']

    def call(self,*args,input=None):
        return subprocess.run([self.adb,*args],input=input,check=True,capture_output=True,timeout=40).stdout

    def shell(self,*args,input=None):
        return self.call('shell','run-as',self.package,*args,input=input)

    def start(self):
        self.call('shell','am','start','-n',self.package+'/coverage.fixture.MainActivity')

    def stop(self):
        self.call('shell','am','force-stop',self.package)

    def ui(self):
        self.call('shell','uiautomator','dump','/data/local/tmp/coverage-p2-matrix.xml')
        return ET.fromstring(self.call('shell','cat','/data/local/tmp/coverage-p2-matrix.xml'))

    def tap(self,label):
        nodes = [n for n in self.ui().iter('node') if n.get('package') == self.package and n.get('text') == label]
        if len(nodes) != 1:
            raise AssertionError('fixture button is not visible: '+label)
        a,b,c,d = map(int,re.findall(r'\d+',nodes[0].get('bounds')))
        self.call('shell','input','tap',str((a+c)//2),str((b+d)//2))

    def queue(self):
        raw = self.call('exec-out','run-as',self.package,'tar','-cf','-','no_backup/coverage-v1')
        files = {}
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            for member in archive:
                if member.isfile():
                    files[member.name] = archive.extractfile(member).read()
        objects = {}
        for path,raw in files.items():
            if path.endswith('/envelope.json'):
                directory = path.rsplit('/',1)[0]
                envelope = json.loads(raw)
                payload = files.get(directory+'/payload.exec')
                if payload is not None and hashlib.sha256(payload).hexdigest() != envelope['sha256']:
                    raise AssertionError('queue payload changed')
                objects[envelope['metadata']['run_id']] = dict(directory=directory,envelope=envelope,payload=payload,
                    receipt=json.loads(files[directory+'/receipt.json']) if directory+'/receipt.json' in files else None)
        return objects

    def current(self):
        return {k:v for k,v in self.queue().items() if v['envelope']['metadata']['build_id'] == self.build}

    def fault(self,mode,run_id=None):
        identifier = uuid.uuid4().hex
        durable_json(self.output/'fault.json',dict(id=identifier,mode=mode,run_id=run_id))
        return identifier

    def events(self,identifier):
        path = self.output/'http-receipts.jsonl'
        return [v for v in (json.loads(line) for line in path.read_text().splitlines()) if v['id'] == identifier and v['mode'] != 'normal'] if path.exists() else []

    def wait(self,check,seconds=30):
        deadline = time.monotonic()+seconds
        while time.monotonic()<deadline:
            value = check()
            if value:return value
            time.sleep(.5)
        raise AssertionError('device condition timed out')

    def pending(self):
        return {k:v for k,v in self.current().items() if v['receipt'] is None and v['payload'] is not None}

    def upload(self):
        self.tap('SDK UPLOAD')

    def flush(self):
        self.fault('normal')
        self.upload()
        # A periodic snapshot created after the explicit batch can remain pending.
        self.wait(lambda:any(v['receipt'] for v in self.current().values()),60)

    def verify_retained(self,original):
        current = self.queue()
        for run,obj in original.items():
            if run not in current or current[run]['payload'] != obj['payload'] or current[run]['envelope'] != obj['envelope']:
                raise AssertionError('pending identity or bytes lost')


def verify(device,case):
    device.start()
    device.wait(lambda:any(n.get('text') == 'SDK UPLOAD' for n in device.ui().iter('node')))
    baseline = device.queue()
    old = {k:v for k,v in baseline.items() if v['envelope']['metadata']['build_id'] != device.build and v['payload'] is not None}
    if case in ('http_500','http_409','wrong_receipt','timeout','before_receipt_crash'):
        original = device.pending()
        if not original:
            device.stop();device.start()
            original = device.wait(device.pending)
        run = next(iter(original))
        mode = 'hold' if case in ('timeout','before_receipt_crash') else case
        identifier = device.fault(mode,run)
        device.upload()
        device.wait(lambda:device.events(identifier))
        if case == 'timeout':
            print('Waiting for actual read timeouts; checking owner periodic saves during blocked HTTP',flush=True)
            device.wait(lambda:len(device.events(identifier)) == 3,100)
            device.wait(lambda:any(v['envelope']['metadata']['trigger_reason']=='foreground_periodic' and k not in original for k,v in device.pending().items()),40)
            # Let the third 30-second read timeout finish; no fourth retry is allowed.
            start = time.monotonic()
            while time.monotonic()-start < 33:time.sleep(.5)
            if len(device.events(identifier)) != 3:raise AssertionError('retry is not bounded')
        elif case == 'before_receipt_crash':
            device.stop()
        else:
            attempts = 3 if case == 'http_500' else 1
            device.wait(lambda:len(device.events(identifier)) == attempts)
            time.sleep(2)
        device.verify_retained({run:original[run]})
        events = device.events(identifier)
        if len({(e['run_id'],e['sha256'],e['metadata_sha256']) for e in events}) != 1:
            raise AssertionError('retry changed immutable identity')
        device.fault('normal')
        (device.output/('release-'+identifier)).touch()
        if case == 'before_receipt_crash':device.start()
        device.upload()
        device.wait(lambda:device.current().get(run,{}).get('receipt'),90)
        evidence = dict(case=case,attempts=len(events),original_run_recovered=True,immutable_retry=True)
    elif case == 'temporary_recovery':
        device.stop();device.start()
        original = device.wait(device.pending)
        run,obj = next(iter(original.items()))
        device.stop()
        parent = obj['directory'].rsplit('/',1)[0]
        device.shell('mv',obj['directory'],parent+'/.tmp-'+run)
        device.start()
        device.wait(lambda:device.current().get(run,{}).get('directory') == obj['directory'])
        device.verify_retained({run:obj})
        evidence = dict(case=case,original_identity_recovered=True)
    elif case == 'capacity':
        original = device.pending()
        filler = 'no_backup/coverage-v1/.verification-capacity'
        try:
            device.shell('truncate','-s',str(128*1024*1024),filler)
            device.stop();device.start()
            time.sleep(2)
            device.verify_retained(original)
            device.tap('SDK STATUS')
            texts = [n.get('text','') for n in device.ui().iter('node')]
            if not any('pending retained' in t for t in texts):raise AssertionError('capacity failure is not visible')
        finally:device.shell('rm',filler)
        evidence = dict(case=case,pending_preserved=True,visible_failure=True)
    elif case == 'after_receipt_recovery':
        device.fault('normal');device.upload()
        confirmed = device.wait(lambda:{k:v for k,v in device.current().items() if v['receipt']})
        run,obj = next(iter(confirmed.items()))
        payload = device.output/'runtime/data/cycles'/obj['envelope']['metadata']['cycle_id']/'runs'/run/'payload.exec'
        raw = payload.read_bytes()
        if hashlib.sha256(raw).hexdigest() != obj['envelope']['sha256']:raise AssertionError('server fixture bytes differ')
        device.stop()
        # Construct the exact post-receipt/pre-unlink crash state with original
        # server-persisted bytes. This is recovery verification, not timed kill proof.
        device.shell('dd','of='+obj['directory']+'/payload.exec',input=raw)
        device.start();device.upload()
        device.wait(lambda:device.current().get(run,{}).get('payload') is None)
        evidence = dict(case=case,constructed_crash_state=True,validated_receipt_cleanup=True)
    else:raise ValueError('unsupported case')
    device.verify_retained(old)
    evidence['old_build_pending_preserved'] = len(old)
    durable_json(device.output/('device-'+case+'.json'),evidence)
    print(json.dumps(evidence,sort_keys=True),flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--case',required=True)
    args = p.parse_args()
    verify(Device(args.adb,args.output.resolve()),args.case)
