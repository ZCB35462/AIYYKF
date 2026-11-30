import React,{useEffect,useState} from 'react';
import {api} from '../../app/api';
import {MaintenancePage,TaskBadge,TaskErrors,useMaintenance,useTaskPolling} from './MaintenancePage';
import type {MaintenanceTask} from './adminWorkspaceModel';

interface EmbeddingView {provider:string;base_url:string;model:string;api_key_set:boolean;revision:number;tasks:MaintenanceTask[]}
export function EmbeddingMaintenance({csrf}:{csrf:string}){
  const resource=useMaintenance<EmbeddingView>('/api/admin/workspace/embedding');const {data,reload,setError}=resource;
  const [provider,setProvider]=useState('auto');const [base,setBase]=useState('');const [model,setModel]=useState('');const [key,setKey]=useState('');const [busy,setBusy]=useState(false);
  useEffect(()=>{if(data){setProvider(data.provider);setBase(data.base_url);setModel(data.model);}},[data?.revision]);
  useTaskPolling(data?.tasks,reload);
  async function save(){if(!data)return;setBusy(true);setError('');try{await api('/api/admin/workspace/embedding',{method:'POST',csrf,body:{request_id:crypto.randomUUID(),provider,base_url:base.trim(),model:model.trim(),...(key?{api_key:key}:{}),expected_revision:data.revision}});setKey('');await reload();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <div className="maintenance-embedding"><MaintenancePage title="检索连接" {...resource} refresh={reload}>{data&&<><p className="maintenance-subtle">{data.api_key_set?'密钥已配置':'密钥未配置'}</p><form onSubmit={e=>{e.preventDefault();void save();}}><div className="maintenance-form-grid"><label>检索方式<select aria-label="检索方式" value={provider} onChange={e=>setProvider(e.target.value)}><option value="auto">远程向量服务</option><option value="hash">本地演示向量</option></select></label><label>检索服务地址<input type="url" aria-label="检索服务地址" value={base} onChange={e=>setBase(e.target.value)}/></label><label>检索模型名称<input aria-label="检索模型名称" value={model} onChange={e=>setModel(e.target.value)}/></label><label>检索密钥<input type="password" aria-label="检索密钥" autoComplete="new-password" value={key} onChange={e=>setKey(e.target.value)}/></label></div><footer><button disabled={busy||data.tasks.some(t=>['queued','running'].includes(t.state))}>{busy?'正在提交…':'构建并启用'}</button></footer></form>{data.tasks.slice(0,5).map(task=><section className="maintenance-band" key={task.task_id}><TaskBadge state={task.state}/><TaskErrors task={task}/></section>)}</>}</MaintenancePage></div>;
}
