'use client';
import Link from 'next/link';
export default function AtlasError({reset}:{error:Error;reset:()=>void}) {
  return <main className="v3-recovery"><h1>暂时无法读取这个页面</h1>
    <div><button onClick={reset}>重新读取</button><Link href="/v3">回到今日书桌</Link></div>
  </main>;
}
