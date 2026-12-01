"""Disposable-server response faults after real durable Run persistence.

Imported only by verification harnesses. No production route or SDK fault flag
exists. Commands are private local files, never HTTP-controlled configuration.
"""

import json
import os
from http import HTTPStatus
import threading
import time
from coverage_android.identity import durable_json


def install(server,output,done):
    original = server.RequestHandlerClass._send_json
    lock = threading.Lock()
    counts = {}
    def send(handler,status,payload,extra_headers=None):
        if handler.path.split('?',1)[0] != '/api/v1/runs' or 'run_id' not in payload:
            return original(handler,status,payload,extra_headers)
        control = output / 'fault.json'
        command = json.loads(control.read_bytes()) if control.exists() else dict(id='normal',mode='normal')
        identifier,mode = command['id'],command['mode']
        if command.get('run_id') not in (None,payload['run_id']):
            mode = 'normal'
        if mode not in ('normal','http_500','http_409','wrong_receipt','wrong_size_type','wrong_time_type','hold'):
            raise ValueError('unsupported verification fault')
        with lock:
            counts[identifier] = counts.get(identifier,0)+1
            event = dict(id=identifier,mode=mode,attempt=counts[identifier],status=int(status),
                **{key:payload[key] for key in ('run_id','build_id','cycle_id','sha256','metadata_sha256','size','run_state','idempotent_replay')})
            with (output / 'http-receipts.jsonl').open('ab') as stream:
                stream.write(json.dumps(event,sort_keys=True).encode()+b'\n')
                stream.flush()
                os.fsync(stream.fileno())
            durable_json(output / 'fault-event.json',event)
        if mode == 'hold':
            deadline = time.monotonic()+120
            while not done.is_set() and not (output / ('release-'+identifier)).exists() and time.monotonic()<deadline:
                done.wait(.1)
        elif mode == 'http_500':
            status = HTTPStatus.SERVICE_UNAVAILABLE
        elif mode == 'http_409':
            status = HTTPStatus.CONFLICT
        elif mode == 'wrong_receipt':
            payload = dict(payload,sha256='0'*64)
        elif mode == 'wrong_size_type':
            payload = dict(payload,size=payload['size']+.25)
        elif mode == 'wrong_time_type':
            payload = dict(payload,received_at=1)
        return original(handler,status,payload,extra_headers)
    server.RequestHandlerClass._send_json = send
