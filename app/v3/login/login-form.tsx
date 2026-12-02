'use client';

import { Eye, EyeOff } from 'lucide-react';
import { useRef, useState, type FormEvent } from 'react';
import styles from './login.module.css';

export function LoginForm({ returnTo }: { returnTo: string }) {
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const submitting = useRef(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current || !input.current) return;
    submitting.current = true;
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ accessKey: input.current.value }),
      });
      const result = await response.json().catch(() => null);
      if (!response.ok || result?.ok !== true) {
        setError(typeof result?.error === 'string' ? result.error : '登录未完成，请稍后重试。');
        input.current?.focus();
        return;
      }
      window.location.replace(result.home === '/recordings' ? '/recordings' : returnTo);
    } catch {
      setError('暂时无法连接网站，请检查网络后重试。');
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  return <form className={styles.form} onSubmit={submit} aria-busy={busy}>
    <label htmlFor="v3-access-key">访问密码</label>
    <div className={styles.field}>
      <input id="v3-access-key" type={visible ? 'text' : 'password'} autoComplete="current-password"
        maxLength={256} required ref={input} aria-invalid={!!error} aria-describedby={error?'v3-login-error':undefined}
        onChange={()=>{if(error)setError('');}}/>
      <button type="button" className={styles.reveal} onClick={()=>setVisible(current=>!current)}
        aria-label={visible?'隐藏密码':'显示密码'}>{visible?<EyeOff aria-hidden="true" size={20}/>:<Eye aria-hidden="true" size={20}/>}</button>
    </div>
    {error && <p role="alert" id="v3-login-error" className={styles.error}>{error}</p>}
    <button type="submit" className={styles.submit} disabled={busy}>{busy?'正在登录…':'登录'}</button>
  </form>;
}
