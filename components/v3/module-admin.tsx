import Link from 'next/link';
import {SettingsForm} from '@/components/settings-form';
import {CourseSettings} from '@/components/course-settings';
import {PiazzaSettings} from '@/components/piazza-settings';
import {ServiceSettings} from '@/components/service-settings';
import {GmailImportSettings} from '@/components/gmail-import-settings';
import {AccessPasswordSettings} from '@/components/access-password-settings';
import {AiFeedbackSettings} from '@/components/ai-feedback-settings';
import {BackgroundTasksSettings} from '@/components/background-tasks-settings';
import {DeploymentSettings} from '@/components/deployment-settings';
import {ShortcutPanel} from '@/components/shortcut-panel';
import {ArrowUpRight} from 'lucide-react';
import {getSettings,listCourseSettings,listChanges} from '@/lib/repository';
import {hasCustomOwnerPassword} from '@/lib/owner-password';
import {getPiazzaStatus} from '@/lib/piazza-sync';

export async function Settings({ownerId}:{ownerId:string}) {
  const [settings,courses,piazza]=await Promise.allSettled([getSettings(ownerId),listCourseSettings(),getPiazzaStatus()]);
  return <div className="v3-module-admin">{settings.status==='fulfilled'?<SettingsForm initial={settings.value}/>:<p role="alert">暂时无法读取个人偏好。</p>}
    <details className="v3-fold" open><summary>课程</summary><div>{courses.status==='fulfilled'?<CourseSettings initial={courses.value}/>:<p role="alert">课程数据库暂时不可用。</p>}</div></details>
    <details className="v3-fold"><summary>登录与访问</summary><div><AccessPasswordSettings configured={hasCustomOwnerPassword()}/></div></details>
    <details className="v3-fold"><summary>服务连接</summary><div><ServiceSettings/></div></details>
    <details className="v3-fold"><summary>邮件与 Piazza</summary><div><GmailImportSettings/>{piazza.status==='fulfilled'?<PiazzaSettings initial={piazza.value}/>:<p role="alert">暂时无法读取 Piazza 设置。</p>}</div></details>
    <details className="v3-fold"><summary>AI 反馈</summary><div><AiFeedbackSettings/></div></details>
    <details className="v3-fold"><summary>快捷入口</summary><div><ShortcutPanel/></div></details>
    <Link className="v3-text-action" href="/v3/system">后台任务与部署</Link>
  </div>;
}

export function Operations({timezone}:{timezone:string}) {
  return <div className="v3-module-admin"><nav aria-label="服务器工具" className="v3-service-links">
    <a href="/hermes/">Hermes <ArrowUpRight size={17}/></a><a href="/terminal/">服务器终端 <ArrowUpRight size={17}/></a>
    <a href="/napcat/webui/">NapCat <ArrowUpRight size={17}/></a>
    <Link href="/v3/kernel">课程事实库</Link><Link href="/v3/changes">课程变更</Link>
  </nav><BackgroundTasksSettings timezone={timezone}/><DeploymentSettings/></div>;
}

const labels:Record<string,string>={dates_updated:'截止时间变更',content_updated:'要求变更',submission_updated:'提交状态变更',attachment_updated:'附件变更',prerequisite_updated:'先修条件变更',source_missing:'来源缺失',restored:'来源恢复'};
export async function Changes({timezone}:{timezone:string}) {
  const rows=await listChanges();
  const stamp=new Intl.DateTimeFormat('zh-CN',{timeZone:timezone,month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'});
  function when(value:unknown) {
    const date=typeof value==='string'?new Date(value):null;
    return date&&Number.isFinite(date.valueOf())?stamp.format(date):'未设置';
  }
  return !rows.length?<p>暂无课程变更。</p>:<ol className="v3-changes">{rows.map(row=><li key={row.id}>
    <time dateTime={row.detectedAt}>{when(row.detectedAt)}</time>
    <div><Link className="v3-course-ref" href={'/v3/courses/'+encodeURIComponent(row.courseId)}>{row.courseCode||row.courseName}</Link>
      <h2>{row.title}</h2><p>{labels[row.type]||row.type}</p>
      {row.type==='dates_updated'&&<p><del>{when(row.before?.dates?.dueAt)}</del> → {when(row.after?.dates?.dueAt)}</p>}
    </div></li>)}</ol>;
}
