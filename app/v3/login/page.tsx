import { siteName } from '@/lib/site-brand';
import type { Metadata } from 'next';
import { LoginForm } from './login-form';
import styles from './login.module.css';

export const metadata: Metadata = { title: '登录' };

function returnPath(value: string | string[] | undefined) {
  if (typeof value !== 'string' || value.length > 2048) return '/v3';
  try {
    const target = new URL(value, 'https://v3.invalid');
    const path = target.pathname;
    if (!value.startsWith('/') || target.origin !== 'https://v3.invalid' ||
        !/^\/v3(?:\/[a-zA-Z0-9_-]+)*\/?$/.test(path) || /^\/v3\/login(?:\/|$)/.test(path)) return '/v3';
    return path + target.search + target.hash;
  } catch {
    return '/v3';
  }
}

export default async function Login({ searchParams }: {
  searchParams: Promise<{ returnTo?: string | string[] }>;
}) {
  const { returnTo } = await searchParams;
  return <main className={styles.sheet}>
    <div className={styles.spread}>
      <figure className={styles.plate}>
        <img className={styles.image} src="/v3-art/algae.webp" alt="安娜·阿特金斯以蓝晒法印制的海藻标本"/>
        <figcaption className={styles.credit}><cite lang="la">Bonnemaisonia asparagoides</cite><span lang="en">Anna Atkins, c. 1853</span></figcaption>
      </figure>
      <div className={styles.leaf}>
        <span className={styles.imprint} lang="zh-CN">{siteName}</span>
        <div className={styles.entry}><h1>登录学习室</h1><LoginForm returnTo={returnPath(returnTo)}/></div>
      </div>
    </div>
  </main>;
}
