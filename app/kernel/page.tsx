import { siteName } from '@/lib/site-brand';
import type { Metadata } from 'next';
import Link from 'next/link';
import { requireOwnerPage } from '@/lib/authz';
import { KernelRecords } from './records';
import styles from './kernel.module.css';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: `课程事实库 · ${siteName}` };

export default async function KernelPage() {
  const { authorized } = await requireOwnerPage('/kernel');
  if (!authorized) return <main className={styles.kernel}>
    <h1>Kernel</h1><p>请先登录以查看私人资料。</p><Link href="/login">前往登录</Link>
  </main>;

  return <main className={styles.kernel}>
    <header className={styles.header}>
      <h1>Kernel</h1>
      <p>已确认资料与待核实候选分开显示</p>
    </header>

    <KernelRecords />
  </main>;
}
