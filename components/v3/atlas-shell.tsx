'use client';

import Link from 'next/link';
import {siteName} from '@/lib/site-brand';
import {usePathname} from 'next/navigation';
import {useEffect,useRef} from 'react';
import {ArrowUpRight, BookOpen, List, Settings2} from 'lucide-react';

const groups = [
  {name:'课程',links:[['','今日'],['tasks','截止事项'],['courses','课程目录'],['changes','最近变更']]},
  {name:'学习',links:[['library','资料库'],['recordings','课程录像'],['study','学习问答'],['sketch','绘画笔记'],['vocabulary','词汇本']]},
  {name:'来信与讨论',links:[['mail','邮件'],['piazza','Piazza'],['kernel','课程事实']]},
  {name:'管理',links:[['files','文件'],['settings','设置'],['system','系统'],['ai-usage','AI 用量']]},
] as const;
const primary = [['','今日'],['courses','课程'],['library','资料库'],['recordings','录像'],['study','问答']] as const;
const href=(section:string)=>section?'/v3/'+section:'/v3';

export function AtlasShell({children}:{children:React.ReactNode}) {
  const path=usePathname();
  const section=path.split('/')[2] || '';
  const menu=useRef<HTMLDetailsElement>(null);
  useEffect(()=>{
    if(menu.current)menu.current.open=false;
    function dismiss(event:PointerEvent|KeyboardEvent) {
      const listing=menu.current;
      if(!listing?.open)return;
      if(event instanceof KeyboardEvent) {
        if(event.key!=='Escape')return;
        listing.open=false;
        listing.querySelector('summary')?.focus();
      } else if(!listing.contains(event.target as Node))listing.open=false;
    }
    document.addEventListener('pointerdown',dismiss);
    document.addEventListener('keydown',dismiss);
    return ()=>{document.removeEventListener('pointerdown',dismiss);document.removeEventListener('keydown',dismiss);};
  },[path]);
  if(section==='login')return <div className="v3-atlas">{children}</div>;
  return <div className="v3-atlas" data-section={section || 'overview'}>
    <a className="v3-skip" href="#atlas-content">跳到正文</a>
    <header className="v3-mast"><div className="v3-mast-inner">
      <Link href="/v3" className="v3-signature" aria-label={`${siteName}首页`}><BookOpen aria-hidden="true" size={27} strokeWidth={1.6}/>{siteName}</Link>
      <nav aria-label="常用页面" className="v3-primary">{primary.map(([key,label])=><Link key={key} href={href(key)} aria-current={section===key?'page':undefined}>{label}</Link>)}</nav>
      <div className="v3-actions">
        <Link href="/v3/settings" className="v3-settings" aria-label="设置"><Settings2 size={19}/></Link>
        <details ref={menu} className="v3-index">
          <summary><List size={18} aria-hidden="true"/>目录</summary>
          <nav aria-label="全部页面" className="v3-index-sheet">
            {groups.map(group=><section key={group.name}><h2>{group.name}</h2>
              {group.links.map(([key,label])=><Link key={key} aria-current={section===key?'page':undefined} href={href(key)} onClick={()=>{if(menu.current)menu.current.open=false;}}>{label}</Link>)}
            </section>)}
            <a className="v3-classic" href="/">经典界面 <ArrowUpRight size={14} aria-hidden="true"/></a>
          </nav>
        </details>
      </div>
    </div></header>
    <div className="v3-wrap" id="atlas-content" tabIndex={-1}>{children}</div>
  </div>;
}
