/* Isolated test transport; all coverage states come unchanged from real server projections. */
(async () => {
  const input = await (await fetch('/fixture-data')).json();
  const report = input.presentation;
  const locationNode = {href: 'https://git.example.test/fixture/android/merge_requests/18/diffs'};
  const files = [];
  const expected = new Map();
  for (const detail of Object.values(input.details)) {
    const file = document.createElement('div'); file.className = 'diff-file file-holder'; file.dataset.view = 'inline';
    const title = document.createElement('div'); title.className = 'file-title-name'; title.dataset.title = detail.file.repo_relative_path;
    title.textContent = detail.file.repo_relative_path; file.append(title);
    const content = document.createElement('div'); content.className = 'diff-content';
    const table = document.createElement('table'); const rows = [];
    for (const line of detail.lines) {
      const row = document.createElement('tr'); row.className = 'line_holder new';
      const cell = document.createElement('td'); cell.className = 'new_line new'; cell.dataset.linenumber = line.new_line_number; cell.textContent = line.new_line_number;
      const code = document.createElement('td'); code.textContent = line.source_text;
      const comment = document.createElement('button'); comment.textContent = '+';
      comment.dataset.position = JSON.stringify({...report.mr.diff,position_type:'text',new_path:detail.file.repo_relative_path,new_line:line.new_line_number});
      row.append(cell,code,comment); table.append(row); rows.push(row);
      expected.set(`${detail.file.repo_relative_path}:${line.new_line_number}`,line.state);
    }
    content.append(table); file.append(content); document.querySelector('.diffs').append(file); files.push({file,content,table,rows});
  }
  let active,controller,delayNext=false;
  const settings = {serverOrigin:location.origin};
  async function sendMessage(message) {
    try {
      if(message.action==='RESOLVE_MR') {
        active = await IOSCoverageApiClient.resolveMergeRequest(fetch,settings,{mr:message.mr,pageVersion:message.pageVersion});
        return {ok:true,result:active};
      }
      if(message.action==='LOAD_REPORT_FILE') {
        const snapshot=active;
        if(delayNext) { delayNext=false; await new Promise(resolve=>setTimeout(resolve,1500)); }
        return {ok:true,result:await IOSCoverageApiClient.loadPresentationFile(fetch,settings,snapshot,message.fileId)};
      }
    } catch(error) { return {ok:false,error:error.code || 'service_error'}; }
    return {ok:true};
  }
  function start() {
    controller = IOSCoverageContent.createController({documentNode:document,locationNode,sendMessage,setTimer:setTimeout,clearTimer:clearTimeout});
    controller.start();
  }
  const actions = [];
  function diagnostics() {
    const mismatches=[];let markers=0;
    for(const {file,rows} of files) for(const row of rows) {
      const marker=row.querySelector('.ioscov-line-marker');if(!marker)continue;
      markers++;
      const key=`${file.querySelector('[data-title]').dataset.title}:${row.querySelector('[data-linenumber]').dataset.linenumber}`;
      if(marker.dataset.state!==expected.get(key))mismatches.push(key);
    }
    return {markers,expectedRows:expected.size,mismatches,summary:report.projection.summary,actions};
  }
  const observer=new MutationObserver(()=>{
    const text=JSON.stringify(diagnostics());
    if(document.getElementById('checks').textContent!==text) document.getElementById('checks').textContent=text;
  });observer.observe(document.querySelector('.diffs'),{childList:true,subtree:true,attributes:true});
  document.getElementById('fold').onclick=()=>{
    for(const {file,content,table} of files) {
      if(table.parentNode) { table.remove();file.classList.add('diff-collapsed'); }
      else {content.append(table);file.classList.remove('diff-collapsed');}
    }
    actions.push('fold-toggle');
  };
  document.getElementById('layout').onclick=()=>{
    for(const {file,rows} of files) {file.dataset.view=file.dataset.view==='inline'?'parallel':'inline';for(const row of rows)row.className=file.dataset.view==='parallel'?'line_holder parallel':'line_holder new';}
    actions.push('layout-toggle');
  };
  document.getElementById('wrong').onclick=()=>{
    for(const {rows} of files) {const button=rows[0].querySelector('[data-position]'); const value=JSON.parse(button.dataset.position);value.head_sha='f'.repeat(40);button.dataset.position=JSON.stringify(value);}
    actions.push('wrong-row-sha');
  };
  document.getElementById('stale').onclick=()=>{
    controller.destroy();delayNext=true;start();
    setTimeout(()=>{document.querySelector('.mr-version-dropdown a').href=locationNode.href+'?diff_id=999';},100);
    actions.push('delayed-detail-with-version-change');
  };
  document.getElementById('save').onclick=async()=>{
    await fetch('/record',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(diagnostics())});
    document.getElementById('save').textContent='验证结果已保存';
  };
  start();
})();
