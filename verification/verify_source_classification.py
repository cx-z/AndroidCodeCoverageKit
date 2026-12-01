#!/usr/bin/env python3
"""Replay JVM nonmeasurement against a complete real result without changing its bytes."""

import argparse
import hashlib
import json
from pathlib import Path
import resource
import sys
import time

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PLATFORM/'server'))

from ioscoverage.analysis.android.source_classification import classify,verified_lines
from ioscoverage.analysis.mapping.source_non_executable import non_executable_lines
from ioscoverage.storage.reports import CoverageReportStore


def main():
    """Validate completion, replay every old unknown, and record cost and unchanged counts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    result, output = args.result.resolve(),args.output.resolve()
    if output.exists():
        parser.error('output must be a new private directory')
    CoverageReportStore(result.parent,None)._validate_result_directory(
        result,'complete.json','cycle_input_set_sha256',result.name)
    output.mkdir(parents=True,mode=0o700)
    bundle = {name:(result/name).read_bytes() for name in ('source-index.json','class-index.json')}
    index = json.loads(bundle['source-index.json'])
    sources = {(s['source_root_id'],s['path']):s for s in index['files']}
    for source in sources.values():
        bundle[source['archive_path']] = (result/'source-snapshots'/source['sha256']).read_bytes()
    raw = json.loads((result/'line-evidence.json').read_bytes())
    started = time.monotonic()
    document = classify(bundle,result/'engine',raw['lines'],raw['instrumentation_exclusions'])
    proof = verified_lines(document,index)
    elapsed = time.monotonic()-started
    text = json.dumps(document,sort_keys=True,separators=(',',':')).encode()+b'\n'
    (output/'source-classification.json').write_bytes(text)
    main_roots = {r['source_root_id'] for r in index['roots'] if r['kind']=='main'}
    main_sources = {}
    for (root,path),source in sources.items():
        if root in main_roots:
            if path in main_sources:
                raise ValueError('ambiguous main source')
            main_sources[path] = root,source
    rows = json.loads((result/'cumulative-line-coverage.json').read_bytes())['lines']
    resolved, remaining = [],[]
    before,after = {},{}
    for row in rows:
        state = row['state']
        before[state] = before.get(state,0)+1
        if state=='unknown' and row['repo_relative_path'] in main_sources:
            path,number = row['repo_relative_path'],row['new_line_number']
            root,source = main_sources[path]
            intrinsic = non_executable_lines(path,bundle[source['archive_path']].decode())
            reason = intrinsic.get(number) or proof.get((root,path,number))
            entry = dict(path=path,line=number,text=row['source_text'],reason=reason)
            (resolved if reason else remaining).append(entry)
            if reason:
                state = 'not_measurable'
        after[state] = after.get(state,0)+1
    for state in ('covered','uncovered'):
        if before.get(state,0)!=after.get(state,0):
            raise ValueError('instruction classification changed')
    report = dict(result_input_sha256=result.name,completion_sha256=hashlib.sha256((result/'complete.json').read_bytes()).hexdigest(),
        before=before,after=after,resolved=resolved,remaining=remaining,classification_seconds=elapsed,
        process_peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024),
        sidecar_bytes=len(text),sidecar_sha256=hashlib.sha256(text).hexdigest())
    (output/'evidence.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('resolved','remaining')},ensure_ascii=False))


if __name__=='__main__':
    main()
