'use client';
import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

type Account = {id:string;name:string};
const endpoint = '/api/auth/accounts';
export function ViewerAccountSettings() {
  const [accounts,setAccounts] = useState<Account[]>([]);
  const [name,setName] = useState(''), [password,setPassword] = useState('');
  const [busy,setBusy] = useState(false), [message,setMessage] = useState('');
  async function refresh() {
    const response = await fetch(endpoint,{cache:'no-store'});
    if (!response.ok) throw new Error('无法读取账号');
    setAccounts((await response.json()).accounts);
  }
  useEffect(()=>{void refresh().catch(()=>setMessage('无法读取账号'));},[]);
  async function change(id?:string) {
    setBusy(true); setMessage('');
    try {
      const response = await fetch(endpoint,{method:id?'DELETE':'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify(id?{id}:{name,password})});
      if (!response.ok) throw new Error((await response.json()).error || '保存失败');
      if (!id) {setName('');setPassword('');}
      await refresh(); setMessage(id?'账号已停用':'账号已创建');
    } catch(error) {setMessage(error instanceof Error?error.message:'操作失败');}
    finally {setBusy(false);}
  }
  return <section className="mt-6 rounded-3xl border bg-card p-6">
    <h2 className="font-semibold">录像观看账号</h2>
    <p className="mt-2 text-sm text-muted-foreground">在登录页输入该账号的密码，即可查看课程录像、已有字幕和讲义。</p>
    <form className="my-4 flex flex-wrap items-end gap-2" onSubmit={e=>{e.preventDefault();void change();}}>
      <label>账号名称<Input required maxLength={64} value={name} onChange={e=>setName(e.target.value)}/></label>
      <label>专用密码<Input required type="password" autoComplete="new-password" minLength={8} maxLength={128} value={password} onChange={e=>setPassword(e.target.value)}/></label>
      <Button disabled={busy}>创建账号</Button>
    </form>
    <ul>{accounts.map(account=><li key={account.id} className="flex items-center justify-between border-t py-2">
      {account.name}<Button variant="outline" disabled={busy} onClick={()=>{if(window.confirm('停用此账号并注销其会话？'))void change(account.id);}}>停用</Button>
    </li>)}</ul>
    <p role="status">{message}</p>
  </section>;
}
