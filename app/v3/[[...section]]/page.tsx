import type {ReactNode} from 'react';
import {notFound,redirect} from 'next/navigation';
import V3Home from '@/components/v3/home';
import {Courses,CourseDetail,Tasks} from '@/components/v3/module-course';
import {DocumentReader} from '@/components/v3/module-reader';
import {Settings,Operations,Changes} from '@/components/v3/module-admin';
import {StudyWorkbench} from '@/components/study-workbench';
import {LibraryCenter} from '@/components/library-center';
import {CourseFileBrowser} from '@/components/course-file-browser';
import {RecordingPlayer} from '@/components/recording-player';
import {RecordingSyncControl} from '@/components/recording-sync-control';
import {MailCenter} from '@/components/mail-center';
import {PiazzaCenter} from '@/components/piazza-center';
import {SketchWorkspace} from '@/components/sketch-workspace';
import {VocabularyPanel} from '@/components/vocabulary-panel';
import {AiUsagePanel} from '@/components/ai-usage-panel';
import {KernelRecords} from '@/app/kernel/records';
import {requireOwnerPage} from '@/lib/authz';
import {getSettings,listCourseSettings} from '@/lib/repository';
import {getPiazzaStatus} from '@/lib/piazza-sync';
import {tutorState} from '@/lib/tutor';
import {studyAnswerBackend} from '@/lib/study-answer';
import '@/components/v3/module.css';

export const dynamic='force-dynamic';

const labels={
  courses:'课程目录',tasks:'作业截止',study:'学习问答',library:'资料库',files:'文件树',
  recordings:'课程录像',mail:'课程邮件',piazza:'Piazza 讨论',sketch:'手写画册',vocabulary:'生词本',
  changes:'课程变更',kernel:'课程事实库','ai-usage':'AI 用量',settings:'设置',system:'系统管理',
} as const;
type Section=keyof typeof labels;
type RouteProps={params:Promise<{section?:string[]}>;searchParams:Promise<{page?:string|string[]}>};
function hasSection(key:string):key is Section {return Object.hasOwn(labels,key);}

export async function generateMetadata({params}:RouteProps) {
  const [key]=(await params).section??[];
  return {title:key&&hasSection(key)?labels[key]:'学习总览'};
}

export default async function Workspace({params,searchParams}:RouteProps) {
  const parts=(await params).section??[];
  const [key,id]=parts;
  if(key&&!hasSection(key))notFound();
  if(parts.length>1&&(parts.length!==2||!['library','courses'].includes(key)||!id||id.length>256||/[\/\\\x00-\x1f]/.test(id)||id==='.'||id==='..'))notFound();
  const path='/v3'+parts.map(part=>'/'+encodeURIComponent(part)).join('');
  const {user,authorized}=await requireOwnerPage(path);
  if(!authorized) {
    const page=(await searchParams).page;
    const target=typeof page==='string'&&key==='library'&&id&&/^[1-9]\d*$/.test(page)?path+'?page='+page:path;
    redirect('/v3/login?returnTo='+encodeURIComponent(target));
  }
  if(!key)return <V3Home/>;
  const section=key as Section;
  const timezone=async()=>(await getSettings(user.userId)).timezone;
  const courses=async()=>(await listCourseSettings()).filter(c=>c.enabled);
  let body:ReactNode;
  switch(section){
    case 'courses': body=id?<CourseDetail id={id} timezone={await timezone()}/>:<Courses/>;break;
    case 'tasks': body=<Tasks timezone={await timezone()}/>;break;
    case 'library': body=id?<DocumentReader id={id} ownerId={user.userId} page={(await searchParams).page}/>:<LibraryCenter basePath="/v3" courses={await courses()}/>;break;
    case 'study': body=<StudyWorkbench basePath="/v3" courses={await courses()} factsOnly={process.env.STUDY_FACTS_ONLY==='true'} kernelEnabled={studyAnswerBackend()==='kernel'}/>;break;
    case 'recordings': body=<><RecordingPlayer/><details className="v3-fold"><summary>录像同步与授权</summary><div><RecordingSyncControl settingsHref="/v3/settings"/></div></details></>;break;
    case 'files': body=<CourseFileBrowser courses={(await courses()).map(c=>({id:c.id,name:c.name||c.code}))}/>;break;
    case 'mail': body=<MailCenter settingsHref="/v3/settings" courses={await courses()}/>;break;
    case 'piazza': body=<PiazzaCenter settingsHref="/v3/settings" initialStatus={await getPiazzaStatus()}/>;break;
    case 'sketch': body=<SketchWorkspace/>;break;
    case 'vocabulary': {
      const [state,enabled]=await Promise.all([tutorState(user.userId),courses()]);
      body=<VocabularyPanel automatic={state.vocabulary} courses={enabled}/>;break;
    }
    case 'changes': body=<Changes timezone={await timezone()}/>;break;
    case 'kernel': body=<KernelRecords/>;break;
    case 'settings': body=<Settings ownerId={user.userId}/>;break;
    case 'system': body=<Operations timezone={await timezone()}/>;break;
    case 'ai-usage': body=<AiUsagePanel/>;break;
  }
  return <article className="v3-module" data-workspace={section}>
    {!id&&<header className="v3-module-heading"><h1>{labels[section]}</h1>
      {section==='library'&&<img src="/v3-art/ammonites.webp" alt="" className="v3-library-plate"/>}</header>}
    <div className="v3-module-content">{body}</div>
  </article>;
}
