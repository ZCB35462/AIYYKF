import React, { useRef, useState } from 'react';
import { api } from '../../app/api';
import { useAuth } from '../../app/auth';
import { MarkdownText } from '../../app/MarkdownText';
import { MaintenanceDialog, MaintenancePage, useMaintenance } from './MaintenancePage';
import { businessTime, feedbackLabel } from './adminWorkspaceModel';

interface FeedbackItem { feedback_id:string; result_id:string; target:string; comment:string; submitter_id:string; submitted_at?:string; business_state:string; assignee?:string; revision:number; handling_events:{actor:string;state:string;note:string;at:string}[] }
interface Evidence { question:string; workspace:string; result:{ answer?:string; content?:string; citations?:{title:string;snippet:string}[] } }
export function FeedbackMaintenancePage() {
  const { me } = useAuth(); const csrf = me?.csrf_token || '';
  const resource = useMaintenance<{items:FeedbackItem[]}>('/api/admin/workspace/feedback'); const {data,setError,reload} = resource;
  const [filter,setFilter] = useState('pending'); const [selected,setSelected] = useState<FeedbackItem|null>(null);
  const [state,setState] = useState('in_progress'); const [note,setNote] = useState(''); const [busy,setBusy] = useState(false);
  const [evidence,setEvidence] = useState<Evidence|null>(null); const [evidenceError,setEvidenceError] = useState('');
  const evidenceSequence=useRef(0);
  function select(item:FeedbackItem) { evidenceSequence.current++; setSelected(item); setState(item.business_state==='pending'?'in_progress':item.business_state); setError(''); setNote(''); setEvidence(null); setEvidenceError(''); }
  async function save() {
    if(!selected) return; setBusy(true);
    try { await api('/api/admin/workspace/feedback/'+selected.feedback_id, {method:'PATCH',csrf,body:{state,note,expected_revision:selected.revision}}); setSelected(null); setNote(''); await reload(); }
    catch(e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  async function readEvidence() {
    if(!selected) return; setEvidence(null);setEvidenceError('');
    const request=++evidenceSequence.current;
    try { const value=await api<Evidence>('/api/admin/workspace/feedback/'+selected.feedback_id+'/evidence'); if(request===evidenceSequence.current)setEvidence(value); }
    catch(e) { if(request===evidenceSequence.current)setEvidenceError((e as Error).message); }
  }
  const visible = data?.items.filter(v=>!filter||(v.business_state||'pending')===filter) || [];
  return <MaintenancePage title="问题反馈" {...resource} refresh={reload}>
    <div className="maintenance-toolbar"><select aria-label="处理状态" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">全部状态</option>{['pending','in_progress','resolved','closed'].map(s=><option key={s} value={s}>{feedbackLabel(s)}</option>)}</select></div>
    <div className="maintenance-table-wrap"><table><caption className="sr-only">问题队列</caption><thead><tr><th scope="col">问题</th><th scope="col">来源</th><th scope="col">提交人</th><th scope="col">提交时间</th><th scope="col">处理人</th><th scope="col">状态</th><th scope="col">操作</th></tr></thead><tbody>{visible.map(v=><tr key={v.feedback_id}><td className="maintenance-problem">{v.comment}</td><td>{v.target==='knowledge'?'制度问答':'经营分析'}</td><td>{v.submitter_id}</td><td>{businessTime(v.submitted_at)}</td><td>{v.assignee||'未认领'}</td><td>{feedbackLabel(v.business_state)}</td><td><button className="maintenance-text" onClick={()=>select(v)}>处理</button></td></tr>)}</tbody></table>{!visible.length&&<p className="maintenance-empty">当前队列没有问题</p>}</div>
    <MaintenanceDialog title="处理反馈" open={!!selected} close={()=>setSelected(null)}>{selected&&<form onSubmit={e=>{e.preventDefault();void save();}}>
      <p>{selected.comment}</p><p className="maintenance-subtle">{selected.submitter_id} · {selected.target==='knowledge'?'制度问答':'经营分析'}</p>
      <button type="button" className="maintenance-secondary" onClick={()=>void readEvidence()}>查看本轮依据</button>
      {evidenceError&&<p role="alert">{evidenceError}</p>}{evidence&&<section className="maintenance-band"><h3>{evidence.question}</h3><MarkdownText text={evidence.result.answer||evidence.result.content||''}/>{evidence.result.citations?.map((c,i)=><div key={i}><b>{c.title}</b><MarkdownText text={c.snippet}/></div>)}</section>}
      <label className="maintenance-full-label">处理状态<select aria-label="处理状态" value={state} onChange={e=>setState(e.target.value)}>{['pending','in_progress','resolved','closed'].map(s=><option key={s} value={s}>{feedbackLabel(s)}</option>)}</select></label>
      <label className="maintenance-full-label">处理说明<textarea aria-label="处理说明" required={['resolved','closed'].includes(state)} value={note} maxLength={2000} onChange={e=>setNote(e.target.value)}/></label>
      {selected.handling_events.map((event,i)=><p key={i} className="maintenance-subtle">{businessTime(event.at)} · {event.actor} · {feedbackLabel(event.state)}<br/>{event.note}</p>)}
      {resource.error&&<p role="alert" className="maintenance-error">{resource.error}</p>}<footer><button disabled={busy}>{state==='in_progress'?'认领并保存':'保存处理结果'}</button></footer>
    </form>}</MaintenanceDialog>
  </MaintenancePage>;
}
