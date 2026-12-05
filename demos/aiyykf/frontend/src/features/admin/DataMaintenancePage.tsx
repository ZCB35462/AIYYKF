import React, { useEffect, useRef, useState } from 'react';
import { Download, RotateCcw, Upload } from 'lucide-react';
import { api } from '../../app/api';
import { useAuth } from '../../app/auth';
import { MaintenanceDialog, MaintenancePage, TaskBadge, TaskErrors, useMaintenance, useTaskPolling } from './MaintenancePage';
import { businessTime, formatCents, type MaintenanceTask } from './adminWorkspaceModel';
import { SemanticCatalogPanel } from './SemanticCatalogPanel';

interface DataView { revision: number; active: { dataset_id: string; rows: number; imported_at?: string; is_demo: boolean; coverage: {start: string; end: string} } | null; can_restore: boolean; tasks: MaintenanceTask[]; metrics: {id: string; name: string; available: boolean; reason?: string}[] }
function storedView(): 'model' | 'connection' | 'files' {
  try {
    const value = sessionStorage.getItem('aiyykf.admin.data.view');
    return value === 'files' || value === 'connection' ? value : 'model';
  } catch { return 'model'; }
}
export function DataMaintenancePage() {
  const { me } = useAuth(); const csrf = me?.csrf_token || '';
  const resource = useMaintenance<DataView>('/api/admin/workspace/data'); const { data, setError, reload } = resource;
  const [busy, setBusy] = useState(false); const [selected, setSelected] = useState<string | null>(null); const [restore, setRestore] = useState(false);
  const [view, setView] = useState<'model'|'connection'|'files'>(storedView);
  const [viewResolved, setViewResolved] = useState(false);
  useEffect(() => {
    try { sessionStorage.setItem('aiyykf.admin.data.view', view); } catch { /* storage is optional */ }
  }, [view]);
  useEffect(() => {
    if (!data || viewResolved) return;
    if (!data.active) setView('files');
    setViewResolved(true);
  }, [data, viewResolved]);
  const upload = useRef<HTMLInputElement>(null);
  useTaskPolling(data?.tasks, reload);
  const task = data?.tasks.find(t => t.task_id === selected);
  async function submit(file?: File) {
    if (!file) return; setBusy(true); setError('');
    try {
      if (file.size > 8*1024*1024) throw new Error('数据包超过8MB，请缩小后重试');
      const bytes = new Uint8Array(await file.arrayBuffer()); let binary = '';
      for (let i=0; i<bytes.length; i+=8192) binary += String.fromCharCode(...bytes.subarray(i,i+8192));
      const result = await api<MaintenanceTask>('/api/admin/workspace/data/import', { method: 'POST', csrf, body: { request_id: crypto.randomUUID(), filename: file.name, content_base64: btoa(binary) } });
      setSelected(result.task_id); await reload();
    } catch(e) { setError((e as Error).message); } finally { setBusy(false); if(upload.current) upload.current.value=''; }
  }
  async function switchVersion(revert = false) {
    if (!data || (!task && !revert)) return; setBusy(true); setError('');
    try { await api(revert ? '/api/admin/workspace/data/restore' : `/api/admin/workspace/data/${task!.task_id}/activate`, { method: 'POST', csrf, body: { expected_revision: data.revision } }); setRestore(false); setSelected(null); await reload(); }
    catch(e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function cancel() { if(!task) return; try { await api(`/api/admin/workspace/tasks/${task.task_id}/cancel`, {method:'POST',csrf,body:{}}); await reload(); } catch(e){setError((e as Error).message);} }
  return <MaintenancePage title="数据与指标" {...resource} refresh={reload} action={view==='files'?<><a className="maintenance-link" href="/api/admin/workspace/data/template"><Download size={16}/>下载模板</a><button disabled={busy} onClick={()=>upload.current?.click()}><Upload size={16}/>{busy?'正在提交…':'更新数据'}</button><input ref={upload} type="file" accept=".zip" aria-label="数据包" className="maintenance-file" onChange={e=>void submit(e.target.files?.[0])}/></>:undefined}>
    <div className="maintenance-tabs" role="tablist" aria-label="数据与指标视图">
      <button role="tab" aria-selected={view==='model'} onClick={()=>setView('model')}>分析数据集</button>
      <button role="tab" aria-selected={view==='connection'} onClick={()=>setView('connection')}>数据连接</button>
    </div>
    {view==='model' && <SemanticCatalogPanel mode="model" onOpenVersions={()=>setView('files')}/>}
    {view==='connection' && <SemanticCatalogPanel mode="connection"/>}
    {view==='files' && data && <><div className="maintenance-toolbar"><button className="maintenance-secondary" onClick={()=>setView('model')}>返回分析数据集</button></div>{data.active ? <section className="maintenance-band"><h3>当前版本 <span className="maintenance-subtle">{data.active.is_demo ? '演示数据' : '导入数据'}</span></h3><dl className="maintenance-facts"><div><dt>数据版本</dt><dd>{data.active.dataset_id}</dd></div><div><dt>覆盖日期</dt><dd>{data.active.coverage.start || '未知'} 至 {data.active.coverage.end || '未知'}</dd></div><div><dt>现金事件</dt><dd>{data.active.rows.toLocaleString()} 条</dd></div><div><dt>导入时间</dt><dd>{businessTime(data.active.imported_at)}</dd></div></dl>{data.can_restore && <button className="maintenance-secondary" onClick={()=>setRestore(true)}><RotateCcw size={15}/>恢复上一版</button>}</section> : <section className="maintenance-band"><h3>尚未导入数据</h3></section>}
    <section className="maintenance-band"><h3>更新记录</h3><div className="maintenance-table-wrap"><table><caption className="sr-only">数据更新任务</caption><thead><tr><th scope="col">提交时间</th><th scope="col">状态</th><th scope="col">行数</th><th scope="col">操作人</th><th scope="col">操作</th></tr></thead><tbody>{data.tasks.map(t=><tr key={t.task_id}><td>{businessTime(t.created_at)}</td><td><TaskBadge state={t.state}/></td><td>{t.report.cash?.rows ?? '未知'}</td><td>{t.owner}</td><td><button className="maintenance-text" onClick={()=>setSelected(t.task_id)}>{t.state==='ready'?'预览并切换':'查看详情'}</button></td></tr>)}{!data.tasks.length&&<tr><td colSpan={5}>暂无更新记录</td></tr>}</tbody></table></div></section>
    </>}
    <MaintenanceDialog title="数据更新详情" open={!!task} close={()=>setSelected(null)}>{task&&<><TaskBadge state={task.state}/><TaskErrors task={task}/>{task.report.cash&&<dl className="maintenance-facts"><div><dt>支付金额</dt><dd>{formatCents(task.report.cash.payment_cent)}</dd></div><div><dt>退款金额</dt><dd>{formatCents(task.report.cash.refund_cent)}</dd></div><div><dt>净收款</dt><dd>{formatCents(task.report.cash.net_cent)}</dd></div><div><dt>覆盖日期</dt><dd>{task.report.coverage?.start} 至 {task.report.coverage?.end}</dd></div><div><dt>库存事件</dt><dd>{task.report.inventory_rows ?? '未知'} 条</dd></div></dl>}{resource.error&&<p role="alert" className="maintenance-error">{resource.error}</p>}<footer>{task.state==='ready'&&<button disabled={busy} onClick={()=>void switchVersion()}>确认切换</button>}{['queued','running','ready'].includes(task.state)&&<button className="maintenance-secondary" onClick={()=>void cancel()}>取消本次更新</button>}</footer></>}</MaintenanceDialog>
    <MaintenanceDialog title="恢复上一版" open={restore} close={()=>setRestore(false)}><p>确认将后续查询切换到上一数据版本？当前历史记录仍保留。</p>{resource.error&&<p role="alert">{resource.error}</p>}<footer><button disabled={busy} onClick={()=>void switchVersion(true)}>确认恢复</button></footer></MaintenanceDialog>
  </MaintenancePage>;
}
