'use client';
import Link from 'next/link';
export default function WorkspaceError({reset}:{reset:()=>void}){
  return <section className="v3-module" role="alert"><header className="v3-module-heading"><h1>暂时无法读取此模块</h1></header>
    <div className="flex flex-wrap gap-4"><button type="button" className="v3-text-action" onClick={reset}>重新加载</button>
      <Link className="v3-text-action" href="/v3">返回今日</Link></div></section>;
}
