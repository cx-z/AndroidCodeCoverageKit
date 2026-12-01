"""Serve real P3 resolver outputs to production Web and extension code in a neutral DOM fixture.

The only substituted boundary is GitLab/extension messaging transport; coverage
comes unchanged from actual completed APK Builds. No existing service is used.
"""
import argparse
import json
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from create_runtime_fixture import PLATFORM
sys.path.insert(0,str(PLATFORM/'server'))
from ioscoverage.web.pages.report import render_coverage_report_page


def serve(args):
    pipeline=args.pipeline.resolve();output=args.output.resolve()
    if not (pipeline.parent/'p3-fixture.json').is_file() or output.exists():raise ValueError('new isolated browser output required')
    output.mkdir(mode=0o700)
    presentation=json.loads((pipeline/'presentation.json').read_bytes());extension_presentation=json.loads((pipeline/'extension-presentation.json').read_bytes());details=json.loads((pipeline/'presentation-details.json').read_bytes())
    cycle=presentation['cycle']['id'];extension=PLATFORM/'chrome_plugins/IOSCoverageGitLabExtension'
    assets=['src/shared/origins.js','src/shared/contracts.js','src/background/api-client.js','src/content/gitlab-url.js',
            'src/content/gitlab-dom-adapter.js','src/content/coverage-renderer.js','src/content/file-annotations.js','src/content/entry.js']
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,value,status=200,mime='application/json',headers=None):
            raw=value if isinstance(value,bytes) else json.dumps(value).encode()
            self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(raw)));
            for key,value in (headers or {}).items():self.send_header(key,value)
            self.end_headers();self.wfile.write(raw)
        def detail(self,file_id,extension=False):
            if file_id not in details:return self.send(dict(error='not_found'),404)
            detail=json.loads(json.dumps(details[file_id]))
            if extension and not extension_presentation['projection']['strict_match']:
                detail['file'].update(measurable=0,changed_line_coverage_percent=None)
            self.send(dict(schema_version=2,presentation_id=presentation['presentation_id'],page_version=presentation['page_version'],
                cycle_id=cycle,mr_iid='18',generation=presentation['report']['generation'],**detail))
        def do_GET(self):
            url=urlsplit(self.path)
            if url.path=='/':
                css='body{font:14px system-ui;margin:20px} td{padding:3px 8px} table{border-collapse:collapse} .ioscov-state-covered{color:green}.ioscov-state-uncovered{color:red}.ioscov-state-unknown{color:#b60}button{margin:5px} pre{white-space:pre-wrap}'
                html='<html><head><title>P3 production extension DOM fixture</title><style>'+css+'</style></head><body><h1>P3 production extension DOM fixture</h1><p>Real APK/exec/worker resolver data; production extension controller, adapter, scheduler and renderer.</p><button id="fold">折叠/展开</button><button id="layout">切换并排</button><button id="wrong">错误行 SHA</button><button id="stale">旧请求晚到/错误版本</button><button onclick="location.reload()">恢复页面</button><button id="save">保存验证结果</button><a href="/web" target="_blank">同一投影 Web</a><pre id="checks"></pre><div class="mr-version-dropdown"><a class="is-active" href="https://git.example.test/fixture/android/merge_requests/18/diffs?diff_id=1">latest version</a></div><div class="diffs"></div>'
                html+=''.join('<script src="/asset/'+a+'"></script>' for a in assets)+'<script src="/bridge.js"></script></body></html>'
                return self.send(html.encode(),mime='text/html; charset=utf-8')
            if url.path=='/bridge.js':return self.send((Path(__file__).parent/'p3_browser_bridge.js').read_bytes(),mime='text/javascript')
            if url.path.startswith('/asset/') and url.path[7:] in assets:return self.send((extension/url.path[7:]).read_bytes(),mime='text/javascript')
            if url.path=='/fixture-data':return self.send(dict(presentation=presentation,details=details))
            if url.path=='/web':return self.send(render_coverage_report_page(cycle),mime='text/html; charset=utf-8')
            if url.path=='/api/v1/auth/session':return self.send(dict(user=dict(role='developer')))
            if url.path==f'/api/v1/cycles/{cycle}/mr-presentation':
                query=parse_qs(url.query)
                if 'file_id' in query:
                    if query.get('presentation_id')!=[presentation['presentation_id']] or query.get('page_version')!=[presentation['page_version']]:
                        return self.send(dict(error='presentation_expired'),409)
                    return self.detail(query['file_id'][0])
                return self.send(presentation)
            self.send(dict(error='not_found'),404)
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))))
            if self.path=='/record':
                (output/'browser-evidence.json').write_text(json.dumps(body,indent=2));return self.send(dict(saved=True))
            if self.path=='/api/v1/integrations/gitlab/merge-request-coverage/resolve':
                if body.get('page_version')!=presentation['page_version']:return self.send(dict(error='page_version_unverified'),409)
                if 'file_id' in body:
                    if body.get('presentation_id')!=presentation['presentation_id']:return self.send(dict(error='presentation_expired'),409)
                    return self.detail(body['file_id'],extension=True)
                return self.send(extension_presentation,headers=json.loads((pipeline/'extension-headers.json').read_bytes()))
            self.send(dict(error='not_found'),404)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    (output/'ready.json').write_text(json.dumps(dict(port=server.server_port,cycle=cycle)))
    print('Browser fixture ready on loopback port',server.server_port,flush=True)
    try:server.serve_forever()
    finally:server.server_close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--pipeline',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    serve(p.parse_args())
