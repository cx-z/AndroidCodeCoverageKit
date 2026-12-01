"""Real locked helper rejection/timeout/JVM-failure controls; no output may publish."""

import argparse
import json
from pathlib import Path
import struct
import sys

PLATFORM=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PLATFORM/'server'))
from ioscoverage.analysis.command_runner import EvidenceCommandRunner


def entry(raw):
    """Locate one genuine exec entry with an independently mutable probe length."""
    if raw[:5]!=bytes.fromhex('01c0c01007'):raise ValueError('exec header differs')
    offset=5
    while offset<len(raw):
        block=raw[offset];offset+=1
        if block==1:offset+=4
        elif block==0x10:
            size=struct.unpack_from('>H',raw,offset)[0];offset+=2+size+16
        elif block==0x11:
            start=offset;offset+=8;length=struct.unpack_from('>H',raw,offset)[0];name=offset+2;offset=name+length
            count=0;count_offset=offset
            for shift in range(0,35,7):
                value=raw[offset];offset+=1;count|=(value&127)<<shift
                if value<128:break
            if 0<count<126 and count%8 not in (0,7):return start,name,count_offset,count
            offset+=(count+7)//8
        else:raise ValueError('unsupported exec framing')
    raise ValueError('no suitable real entry')


def verify(args):
    args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
    raw=args.execution.read_bytes();identifier,name,count_offset,count=entry(raw)
    altered={}
    for kind,position in (('wrong-id',identifier),('wrong-name',name),('wrong-probes',count_offset)):
        value=bytearray(raw);value[position]=count+1 if kind=='wrong-probes' else value[position]^1
        path=args.output/(kind+'.exec');path.write_bytes(value);altered[kind]=path
    runner=EvidenceCommandRunner(args.output,args.jdk)
    outcomes={}
    for kind,payload in list(altered.items())+[('timeout',args.execution),('jvm-failure',args.execution)]:
        target=args.output/(kind+'-engine')
        command=[str(args.jdk/'bin/java'),'-Xmx1m' if kind=='jvm-failure' else '-Xmx512m','-cp',str(args.helper/'lib/*'),
                 'platform.coverage.SameBuildReport',str(args.work/'classes'),str(target),str(payload)]
        result=runner.run(kind,command,timeout_seconds=.001 if kind=='timeout' else 120)
        if result.returncode==0 or target.exists():raise AssertionError('invalid input/failure produced engine output: '+kind)
        outcomes[kind]=dict(exit_code=result.returncode,no_output=True)
    (args.output/'commands.json').write_text(json.dumps(runner.records,indent=2))
    (args.output/'evidence.json').write_text(json.dumps(outcomes,indent=2))
    print('Actual helper wrong ID/name/probe, timeout and JVM failure all rejected without output',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('work','execution','output','jdk','helper'):p.add_argument('--'+name,type=Path,required=True)
    verify(p.parse_args())
