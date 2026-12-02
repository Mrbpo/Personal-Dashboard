'use client';

import {useState} from 'react';
import {useRouter} from 'next/navigation';

export function TaskAction({id,completed=false}:{id:string;completed?:boolean}) {
  const router=useRouter();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  async function update() {
    setBusy(true);setError('');
    try {
      const response=await fetch('/api/tasks/'+encodeURIComponent(id),{method:'PATCH',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({status:completed?'active':'completed',syncCanvas:true})});
      if(!response.ok) throw new Error((await response.json()).error || '任务状态未保存');
      router.refresh();
    } catch(reason) {setError(reason instanceof Error?reason.message:'任务状态未保存');}
    finally {setBusy(false);}
  }
  return <span><button type="button" className="v3-text-action" disabled={busy} onClick={()=>void update()}>
    {busy?'保存中…':completed?'撤销完成':'标记完成'}
  </button>{error&&<span role="alert">{error}</span>}</span>;
}
