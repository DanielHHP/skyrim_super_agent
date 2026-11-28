'use strict';
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const agents = [
  {id:'super',name:'SuperAgent',icon:'✦',role:'理解目标，协调工作',group:''},
  {id:'dev',name:'研发助手',icon:'💻',role:'实现需求，提交代码与测试结果',group:'会员平台建设'},
  {id:'content',name:'内容助手',icon:'📝',role:'整理资料，撰写可审阅的内容',group:'内容生产'},
  {id:'ops',name:'运营助手',icon:'📊',role:'归纳用户反馈，整理运营信息',group:'我的 Agent'}
];
const tasks = [
 {id:'member',title:'开发会员权益展示页面',agent:'dev',model:'Codex CLI',source:'聊天创建',state:'completed',review:'pending',time:'今天 10:42',prompt:'展示会员权益与课程入口，沿用现有设计。提供修改摘要和测试结果，发布前由产品经理确认。',file:'code'},
 {id:'content',title:'撰写会员学习路径文章',agent:'content',model:'Claude Code',source:'聊天创建',state:'running',review:'none',time:'今天 10:38',prompt:'根据课程资料整理学习路径，标注资料来源，完成后交给内容编辑审阅。',file:'article'},
 {id:'feedback',title:'汇总本周用户反馈',agent:'ops',model:'Codex CLI',source:'Automation',state:'completed',review:'accepted',time:'周一 09:12',prompt:'汇总本周反馈，按问题分类，列出需要人工判断的事项。',file:'feedback'}
];
const files = {
 code:['会员权益页面 · 变更摘要','示例交付物\n\n修改范围\n• 会员权益说明和课程入口\n• 移动端展示与空状态\n\n验证记录\n• 页面交互与路由检查\n• 权益数据为空时展示提示\n\n待确认\n产品经理审阅后，再由研发负责人决定是否发布。\n此文件用于展示交付物结构，不代表真实代码或测试结果。'],
 article:['会员学习路径 · 文章草稿','示例草稿｜从第一门课开始建立学习计划\n\n先明确本周想完成的一个目标，再选择对应课程，完成练习后复盘。\n\n资料来源：会员课程资料.md（课程样例）\n待编辑确认：课程名称、推荐顺序与适用人群。\n\n当前任务仍在执行，本草稿仅用于演示阶段产物。'],
 source:['会员课程资料','课程样例资料\n\n主题：企业 AI 工作系统开发\n路径：产品与架构 → 核心链路 → 企业连接 → 场景验收\n使用范围：内容选题与草稿，不包含真实企业资料。'],
 feedback:['用户反馈汇总','示例交付物\n\n问题分类：课程检索、会员权益、学习进度。\n待处理事项：确认会员权益页的说明是否清晰。\n来源：教学用反馈样例。']
};
let activeAgent='super', taskFilter='all', detailTab='run', selectedTask='member', adminTab='overview', counter=0, toastTimer;
const histories = {}, audit = [{action:'审阅通过',object:'汇总本周用户反馈',actor:'林悦',time:'周一 09:18'}];
const stateText = t => ({completed:'已完成',running:'执行中',queued:'待执行 · 演示'}[t.state]);
const reviewText = t => ({pending:'待审阅',accepted:'已通过',changes:'需修改',none:'—'}[t.review]);
const agentFor = id => agents.find(a=>a.id===id) || agents[0];
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,3500);}
function dialog(title,html){$('dialogTitle').textContent=title;$('dialogBody').innerHTML=html;$('dialog').showModal();}
function renderAgents(){
 $('agentList').innerHTML=agents.map(a=>a.id==='super'?`<li><button class="demo-super" data-agent="super" aria-pressed="${activeAgent===a.id}"><div class="thread thread--super ${activeAgent===a.id?'is-active':''}"><span class="liquid-core" aria-hidden="true"><i class="lc-1"></i><i class="lc-2"></i><i class="lc-3"></i><i class="lc-glint lc-glint--a"></i><i class="lc-glint lc-glint--b"></i></span><span class="super-name">SuperAgent</span><span class="super-role">个人工作分身</span></div></button></li>`:`<li class="thread-group">${escapeHtml(a.group)}</li><li><button class="thread ${activeAgent===a.id?'is-active':''}" data-agent="${a.id}" aria-pressed="${activeAgent===a.id}"><span class="demo-thread-label"><span class="agent-avatar">${a.icon}</span><span class="thread__name">${escapeHtml(a.name)}</span></span></button></li>`).join('');
}
function renderChat(){
 const a=agentFor(activeAgent);renderAgents();$('chatTitle').textContent=a.name;$('infoName').textContent=a.name;$('infoRole').textContent=a.role;$('infoAvatar').textContent=a.icon;document.querySelector('.demo-chat-head .demo-muted').textContent=a.id==='super'?'个人工作分身':a.group;
 const history=histories[activeAgent]||[];
 $('messages').innerHTML=history.length?history.map(m=>`<div class="msg ${m.user?'msg--user':'msg--agent'}"><div class="bubble">${escapeHtml(m.text).replace(/\n/g,'<br>')}${m.draft?`<div class="demo-draft"><strong>待确认的工作</strong><p>${escapeHtml(m.draft.title)}</p><p>执行 Agent：${escapeHtml(agentFor(m.draft.agent).name)} · 仅创建演示任务</p><button class="btn btn--primary" data-confirm-draft="${m.draft.id}" ${m.draft.created?'disabled':''}>${m.draft.created?'已创建':'确认创建任务'}</button>${m.draft.created?`<button class="btn" data-task="${m.draft.created}">查看任务 →</button>`:''}</div>`:''}</div></div>`).join(''):`<div class="demo-welcome"><h1>今天，一起完成什么工作？</h1><p>${escapeHtml(a.role)}。从一个具体的工作目标开始。</p><div class="demo-suggestions"><button class="btn" data-sample="dev">开发会员权益页面<small>需求 → 任务 → 代码与测试</small></button><button class="btn" data-sample="content">撰写会员学习路径<small>选题 → 资料 → 可审阅草稿</small></button></div></div>`;
 $('messages').scrollTop=$('messages').scrollHeight;
 $('recentTasks').innerHTML=tasks.filter(t=>activeAgent==='super'||t.agent===activeAgent).slice(0,3).map(t=>`<button class="demo-side-link" data-task="${t.id}"><span>${escapeHtml(t.title)}<small>${stateText(t)} · ${reviewText(t)}</small></span><span>›</span></button>`).join('')||'<p class="demo-muted">暂无任务</p>';
}
function renderTasks(){
 const query=$('taskSearch').value.trim().toLowerCase();const shown=tasks.filter(t=>(taskFilter==='all'||taskFilter==='running'&&t.state==='running'||taskFilter==='review'&&t.review==='pending'||taskFilter==='done'&&t.review==='accepted')&&t.title.toLowerCase().includes(query));
 $('taskRows').innerHTML=shown.map(t=>`<tr><td><button class="demo-task-name" data-task="${t.id}">${escapeHtml(t.title)}</button><span class="demo-small">${escapeHtml(t.id)}</span></td><td>${escapeHtml(agentFor(t.agent).name)}<span class="demo-small">${escapeHtml(t.model)}</span></td><td>${escapeHtml(t.source)}</td><td>${escapeHtml(t.time)}</td><td>—</td><td><span class="status-badge">${stateText(t)}</span></td><td>${reviewText(t)}</td></tr>`).join('');$('taskEmpty').hidden=!!shown.length;
 const pending=tasks.filter(t=>t.review==='pending');$('todoCount').textContent=pending.length;$('todoSummary').textContent=`${pending.length} 项工作等待你的审阅`;$('todoRows').innerHTML=pending.map(t=>`<tr><td>${escapeHtml(t.title)}</td><td>交付审阅</td><td>${escapeHtml(agentFor(t.agent).name)}</td><td><button class="btn" data-task="${t.id}">查看并审阅</button></td></tr>`).join('')||'<tr><td colspan="4">暂无待办事项</td></tr>';$('usageTaskCount').textContent=tasks.length;
}
function renderDetail(){
 const t=tasks.find(t=>t.id===selectedTask);if(!t){location.hash='tasks';return;}
 $('taskTitle').textContent=t.title;$('taskMeta').textContent=`${t.id} · ${t.source} · ${t.time}`;$('taskStatus').textContent=stateText(t);
 document.querySelectorAll('[data-detail]').forEach(b=>{b.classList.toggle('is-active',b.dataset.detail===detailTab);b.setAttribute('aria-selected',b.dataset.detail===detailTab);});
 $('taskFacts').innerHTML=`<dt>执行 Agent</dt><dd>${escapeHtml(agentFor(t.agent).name)}</dd><dt>执行方式</dt><dd>${escapeHtml(t.model)}</dd><dt>创建人</dt><dd>林悦 · 示例账户</dd><dt>审阅状态</dt><dd>${reviewText(t)}</dd>`;
 const steps=t.state==='queued'?[['已创建','工作目标已保存在当前演示页面，刷新后清除。'],['等待执行','静态 Demo 不会启动真实 Worker。']]:[['目标已确认',t.prompt],['Worker 执行',`由${agentFor(t.agent).name}在独立工作区处理。此处为示例事件。`],[t.state==='running'?'正在整理交付物':'交付物已生成',t.state==='running'?'阶段草稿可预览，完成后再提交审阅。':'保留修改说明与验证记录，等待人工审阅。']];
 const content={run:`<h2>执行过程</h2><ul class="demo-timeline">${steps.map(s=>`<li><strong>${s[0]}</strong><p>${escapeHtml(s[1])}</p></li>`).join('')}</ul>`,prompt:`<h2>任务要求</h2><p>${escapeHtml(t.prompt)}</p><h2>验收方式</h2><p>核对交付物是否符合目标，查看来源和验证记录，再决定通过或要求修改。</p>`,output:`<h2>交付物</h2>${t.file?`<div class="demo-artifact"><span>${escapeHtml(files[t.file][0])}</span><button class="btn" data-file="${t.file}">预览</button></div>`:'<p>任务尚未执行，暂无交付物。</p>'}`,usage:'<h2>模型用量</h2><p>输入 Token：—<br>输出 Token：—<br>估算费用：—</p><p class="demo-muted">静态演示未接入 CLI 用量事件与计价数据，未知值不按零费用统计。</p>'};
 $('detailContent').innerHTML=content[detailTab];
 $('reviewPanel').innerHTML=t.state!=='completed'?'<h3>人工审阅</h3><p class="demo-muted">任务完成并生成交付物后，可提交审阅结论。</p>':`<h3>人工审阅</h3><p class="demo-muted">${reviewText(t)} · 审阅只更新演示状态，不会发布内容或合并代码。</p><label for="reviewNote" class="demo-muted">审阅意见</label><textarea id="reviewNote" placeholder="说明通过原因，或需要修改的内容">${escapeHtml(t.note||'')}</textarea><button class="btn btn--primary" data-review="accepted">通过审阅</button><button class="btn" data-review="changes">要求修改</button>`;
}
function renderAdmin(){
 const titles={overview:'使用概览',users:'用户与额度',models:'模型配置',audit:'操作记录'};$('adminTitle').textContent=titles[adminTab];document.querySelectorAll('[data-admin]').forEach(b=>b.classList.toggle('is-active',b.dataset.admin===adminTab));
 const body={overview:`<div class="demo-stats"><div><span>示例成员</span><strong>3</strong><small>产品、内容与管理员</small></div><div><span>演示任务</span><strong>${tasks.length}</strong><small>仅当前页面内存</small></div><div><span>实际费用</span><strong>—</strong><small>未接入用量数据</small></div></div><p class="demo-muted">管理员统一配置可用模型、成员额度与审计范围。</p>`,users:'<table class="ctable"><thead><tr><th>成员</th><th>角色</th><th>月度额度（示例）</th><th>已用</th></tr></thead><tbody><tr><td>林悦</td><td>产品经理</td><td>¥ 200</td><td>—</td></tr><tr><td>陈晨</td><td>内容编辑</td><td>¥ 200</td><td>—</td></tr><tr><td>王宁</td><td>管理员</td><td>¥ 300</td><td>—</td></tr></tbody></table>',models:'<table class="ctable"><thead><tr><th>执行方式</th><th>候选模型</th><th>状态</th></tr></thead><tbody><tr><td>Codex CLI</td><td>由企业配置</td><td>未接入 · 演示</td></tr><tr><td>Claude Code</td><td>由企业配置</td><td>未接入 · 演示</td></tr></tbody></table><p class="demo-muted demo-footnote">实际系统按企业配置、权限和任务策略选择模型，此页不保存密钥。</p>',audit:`<table class="ctable"><thead><tr><th>操作</th><th>对象</th><th>操作人</th><th>时间</th></tr></thead><tbody>${audit.map(x=>`<tr><td>${escapeHtml(x.action)}</td><td>${escapeHtml(x.object)}</td><td>${escapeHtml(x.actor)}</td><td>${escapeHtml(x.time)}</td></tr>`).join('')}</tbody></table><p class="demo-muted demo-footnote">仅展示教学样例和本次页面操作，不是生产审计记录。</p>`};$('adminContent').innerHTML=body[adminTab];
}
function navigate(){
 const hash=location.hash.slice(1)||'chat';let view=hash.startsWith('task/')?'taskdetail':hash;
 if(!['chat','tasks','taskdetail','todo','automation','files','projects','connectors','skills','usage','admin'].includes(view))view='chat';
 if(view==='taskdetail'){selectedTask=hash.slice(5);detailTab='run';renderDetail();}
 document.querySelectorAll('[data-pane]').forEach(p=>p.hidden=p.dataset.pane!==view);$('layout').classList.toggle('layout--admin',view==='admin');
 document.querySelectorAll('[data-view]').forEach(a=>{const active=a.dataset.view===(view==='taskdetail'?'tasks':view);a.classList.toggle('is-active',active);if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
 $('workspaceMenu').classList.remove('is-open');document.querySelector('.topmenu__btn').setAttribute('aria-expanded','false');renderTasks();if(view==='chat')renderChat();if(view==='admin')renderAdmin();
}
const info={connector:['企业文档 MCP','示例配置\n服务地址：由企业管理员提供。\n能力范围：搜索与读取获准文档。\n授权：绑定员工身份，按源系统权限访问。\n此页面不会发起连接。'],github:['GitHub 连接','企业系统中由员工授权访问指定仓库，Agent 只能使用获准操作。\n演示页不获取凭证、不连接 GitHub，也不创建 PR。'],devskill:['研发交付规范','1. 先澄清目标与验收标准。\n2. 在任务工作区修改代码。\n3. 记录验证方式、结果及未解决问题。\n4. 提交可审阅的变更，发布由人确认。'],contentskill:['内容引用与审阅','1. 只读取获准的资料。\n2. 区分来源事实与推断。\n3. 保留引用，资料不足时明确标注。\n4. 完成草稿后交给编辑审阅。']};
document.addEventListener('click',e=>{
 const b=e.target.closest('button,a');if(!b)return;const d=b.dataset;
 if(d.go)location.hash=d.go;
 if(d.task)location.hash=`task/${d.task}`;
 if(d.agent){activeAgent=d.agent;renderChat();}
 if(d.sample){$('composerInput').value=d.sample==='dev'?'请帮我们开发会员权益展示页面，完成代码与测试后交给我审阅。':'请根据课程资料，撰写一篇会员学习路径文章，保留引用来源。';$('composerInput').focus();}
 if(d.filter){taskFilter=d.filter;document.querySelectorAll('[data-filter]').forEach(x=>{x.classList.toggle('is-active',x===b);x.setAttribute('aria-selected',x===b);});renderTasks();}
 if(d.detail){detailTab=d.detail;renderDetail();}
 if(d.file){const f=files[d.file];dialog(f[0],`<pre>${escapeHtml(f[1])}</pre>`);}
 if(d.info){const f=info[d.info];dialog(f[0],`<pre>${escapeHtml(f[1])}</pre>`);}
 if(d.admin){adminTab=d.admin;renderAdmin();}
 if(d.review){const t=tasks.find(t=>t.id===selectedTask);t.note=$('reviewNote').value;t.review=d.review;audit.unshift({action:d.review==='accepted'?'审阅通过':'要求修改',object:t.title,actor:'林悦',time:'刚刚'});renderDetail();renderTasks();toast('已更新本页演示状态');}
 if(d.confirmDraft){const m=(histories[activeAgent]||[]).find(x=>x.draft?.id===d.confirmDraft);if(!m||m.draft.created)return;const id=`demo-${++counter}`;tasks.unshift({id,title:m.draft.title,agent:m.draft.agent,model:document.querySelector('.composer__model').value,source:'聊天创建',state:'queued',review:'none',time:'刚刚',prompt:m.draft.title});m.draft.created=id;audit.unshift({action:'创建演示任务',object:m.draft.title,actor:'林悦',time:'刚刚'});renderChat();renderTasks();toast('演示任务已创建，不会调用真实 Agent');}
 if(d.material){$('materialLabel').textContent='已选择：会员课程资料';$('dialog').close();}
 if(d.invite){$('dialog').close();toast('协作邀请已演示；不会发送消息或变更实际权限');}
});
$('composer').addEventListener('submit',e=>{e.preventDefault();const text=$('composerInput').value.trim();if(!text)return;const history=histories[activeAgent]||=[];history.push({user:true,text});history.push({text:'演示回复：工作目标已收到。请确认以下任务，再交给对应 Agent 执行。',draft:{id:`draft-${++counter}`,title:text,agent:activeAgent==='super'?(/文章|内容|草稿|选题/.test(text)?'content':'dev'):activeAgent}});$('composerInput').value='';renderChat();});
$('composerInput').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();$('composer').requestSubmit();}});
$('taskSearch').addEventListener('input',renderTasks);
$('closeDialog').onclick=()=>$('dialog').close();
$('materialsBtn').onclick=()=>dialog('选择示例资料','<p class="demo-muted">使用教学样例演示资料关联，不上传本地文件。</p><button class="btn" data-material="source">会员课程资料.md</button>');
$('detailsBtn').onclick=()=>{const a=agentFor(activeAgent);dialog(a.name,`<p class="demo-agent-description">${escapeHtml(a.role)}</p><p class="demo-muted">Agent 保留工作角色与方法。底层会话和执行环境由平台管理。</p>`);};
$('inviteBtn').onclick=()=>dialog('邀请协作','<p>在同一 Agent 的工作上下文中协作。</p><p class="demo-muted">示例成员：陈晨（内容编辑）。实际系统需检查项目和资料权限。</p><button class="btn btn--primary" data-invite="true">演示邀请陈晨</button>');
$('newAgent').onclick=()=>{dialog('新建 Agent','<form id="agentForm"><label class="field">Agent 名称<input name="name" required maxlength="24" placeholder="例如：数据分析助手"></label><label class="field">工作职责<textarea name="role" required maxlength="160" placeholder="说明它负责什么工作"></textarea></label><p class="demo-muted">只保存在当前演示页面，刷新后清除。</p><button class="btn btn--primary" type="submit">创建 Agent</button></form>');$('agentForm').onsubmit=e=>{e.preventDefault();const f=new FormData(e.currentTarget);const name=String(f.get('name')).trim(),role=String(f.get('role')).trim();if(!name||!role)return;const a={id:`agent-${++counter}`,name,role,group:'我的 Agent',icon:'🤖'};agents.push(a);activeAgent=a.id;$('dialog').close();renderChat();};};
$('resetDemo').onclick=()=>{location.hash='chat';location.reload();};
document.querySelector('.topmenu__btn').onclick=()=>{const open=$('workspaceMenu').classList.toggle('is-open');document.querySelector('.topmenu__btn').setAttribute('aria-expanded',open);};
document.addEventListener('click',e=>{if(!$('workspaceMenu').contains(e.target)){$('workspaceMenu').classList.remove('is-open');document.querySelector('.topmenu__btn').setAttribute('aria-expanded','false');}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){$('workspaceMenu').classList.remove('is-open');document.querySelector('.topmenu__btn').setAttribute('aria-expanded','false');}});
window.addEventListener('hashchange',navigate);navigate();
