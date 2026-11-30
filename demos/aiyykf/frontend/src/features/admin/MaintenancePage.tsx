import React, { useCallback, useEffect, useRef, useState } from 'react';
import { LoaderCircle, RefreshCw, X } from 'lucide-react';
import { api } from '../../app/api';
import { taskLabel, type MaintenanceTask } from './adminWorkspaceModel';
import './maintenance.css';

export function useMaintenance<T>(path: string, csrf?: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const serial = useRef(0);
  const reload = useCallback(async () => {
    const request = ++serial.current;
    try { const value = await api<T>(path, { csrf }); if (request === serial.current) { setData(value); setError(''); } }
    catch (e) { if (request === serial.current) setError((e as Error).message); }
    finally { if (request === serial.current) setLoading(false); }
  }, [path, csrf]);
  useEffect(() => { setLoading(true); void reload(); return () => { serial.current++; }; }, [reload]);
  return { data, error, setError, loading, reload };
}
export function useTaskPolling(tasks: MaintenanceTask[] | undefined, reload: () => Promise<void>) {
  const active = tasks?.some(t => ['queued', 'running'].includes(t.state));
  useEffect(() => { if (!active) return; const timer = setInterval(() => void reload(), 1200); return () => clearInterval(timer); }, [active, reload]);
}
export function MaintenancePage({ title, loading, error, refresh, action, children }: { title: string; loading: boolean; error: string; refresh: () => Promise<void>; action?: React.ReactNode; children: React.ReactNode }) {
  return <section className="maintenance-page"><header className="maintenance-header"><h2>{title}</h2><div>{action}<button className="maintenance-icon" onClick={() => void refresh()} title="刷新" aria-label="刷新"><RefreshCw size={17}/></button></div></header>
    {error && <p className="maintenance-error" role="alert">{error}</p>}{loading ? <p role="status"><LoaderCircle size={16}/>正在读取…</p> : children}</section>;
}
export function MaintenanceDialog({ title, open, close, children }: { title: string; open: boolean; close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open && !ref.current?.open) ref.current?.showModal(); else if (!open) ref.current?.close(); }, [open]);
  return <dialog ref={ref} className="maintenance-dialog" onClose={()=>{if(!ref.current?.open)close();}}><header><h2>{title}</h2><button type="button" className="maintenance-icon" title="关闭" aria-label="关闭" onClick={close}><X size={19}/></button></header>{children}</dialog>;
}
export function TaskBadge({ state }: { state: string }) { return <span className={`maintenance-status ${state}`}>{taskLabel(state)}</span>; }
export function TaskErrors({ task }: { task: MaintenanceTask }) {
  return <>{task.report.message && <p role={task.state === 'failed' ? 'alert' : 'status'}>{task.report.message}</p>}{task.report.validation?.blocking?.map((text, i) => <p className="maintenance-error" key={i}>{text}</p>)}{task.report.errors?.length ? <div className="maintenance-table-wrap"><table><caption>需修正的数据</caption><thead><tr><th scope="col">文件</th><th scope="col">行号</th><th scope="col">字段</th><th scope="col">修正原因</th></tr></thead><tbody>{task.report.errors.map((e, i) => <tr key={i}><td>{e.file}</td><td>{e.row}</td><td>{e.field}</td><td>{e.message}</td></tr>)}</tbody></table></div> : null}</>;
}
