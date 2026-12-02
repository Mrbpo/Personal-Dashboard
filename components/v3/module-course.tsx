import Link from 'next/link';
import {notFound} from 'next/navigation';
import {ArrowUpRight} from 'lucide-react';
import {CourseLibrary} from '@/components/course-library';
import {MiniAiFeedback} from '@/components/mini-ai-feedback';
import type {LearningTask} from '@/lib/domain';
import {dueWindow,formatTaskDeadline,taskDeadline} from '@/lib/due-window';
import {presentCourse} from '@/lib/course-presentation';
import {conciseRequirement,conciseTaskAction} from '@/lib/task-presentation';
import {statusLabels} from '@/lib/task-rules';
import {getCourseDetail,listCourseSettings,listTasks} from '@/lib/repository';
import {safeSourceHref} from '@/lib/uiv2/sections';
import {TaskAction} from './module-task-action';

function Task({task,timezone,showCourse=false}:{task:LearningTask;timezone:string;showCourse?:boolean}) {
  const source=safeSourceHref(task.sourceUrl);
  return <li className="v3-task">
    <div className="v3-task-date">{formatTaskDeadline(task,timezone)}</div>
    <div className="v3-task-body">{showCourse&&<Link className="v3-course-ref" href={'/v3/courses/'+encodeURIComponent(task.courseId)}>{task.courseCode}</Link>}
      <details><summary>{conciseTaskAction(task)}</summary>
        <p>{conciseRequirement(task)}</p>
        {task.requirements.length>0&&<ul>{task.requirements.map((item,index)=><li key={index}>{item}</li>)}</ul>}
        <small>{statusLabels[task.canvasStatus]}{task.pointsPossible!=null&&' / '+task.pointsPossible+' 分'}</small>
        {task.evidence&&<blockquote>{task.evidence}</blockquote>}
        {source&&<a className="v3-text-action" href={source} target="_blank" rel="noreferrer">查看课程来源 <ArrowUpRight size={14}/></a>}
        {task.analysisStatus==='complete'&&task.confidence!=='certain'&&<MiniAiFeedback sourceType="course-analysis" sourceId={task.id} metadata={{courseId:task.courseId}}/>}
      </details>
    </div>{task.canvasStatus!=='completed'&&<TaskAction id={task.id} completed={task.localStatus==='completed'}/>}
  </li>;
}

export async function Tasks({timezone}:{timezone:string}) {
  const now=Date.now(), tasks=dueWindow(await listTasks(),timezone,now);
  const overdue=tasks.filter(task=>taskDeadline(task,timezone,now)?.overdue);
  const upcoming=tasks.filter(task=>!taskDeadline(task,timezone,now)?.overdue);
  const groups = [{title:'最近 7 天已截止',rows:overdue},{title:'未来 16 天',rows:upcoming}];
  return <div className="v3-ledger">{groups.map(({rows,title})=>{
    return <section key={title}><h2>{title} <small>{rows.length}</small></h2>
      {rows.length?<ul>{rows.map(task=><Task key={task.id} task={task} timezone={timezone} showCourse/>)}</ul>:<p>没有待处理的作业。</p>}</section>;
  })}</div>;
}

export async function Courses() {
  const courses=(await listCourseSettings()).filter(c=>c.enabled);
  return <div className="v3-course-directory">{!courses.length&&<p>还没有启用的课程。<Link href="/v3/settings">管理课程</Link></p>}
    {courses.map(course=>{
      const {displayCode,courseTitle}=presentCourse(course.code,course.name);
      return <Link key={course.id} href={'/v3/courses/'+encodeURIComponent(course.id)}>
        <strong>{displayCode}</strong><span>{courseTitle}</span><ArrowUpRight aria-hidden="true"/>
      </Link>;
    })}</div>;
}

export async function CourseDetail({id,timezone}:{id:string;timezone:string}) {
  const course=await getCourseDetail(id);if(!course) notFound();
  const {displayCode,courseTitle}=presentCourse(course.course.code,course.course.name);
  const completed=course.tasks.filter(t=>t.localStatus==='completed'||t.canvasStatus==='completed');
  const current=course.tasks.filter(t=>!completed.includes(t));
  const priorities=Array.isArray(course.summary?.priorities)?course.summary.priorities.filter((x:unknown)=>typeof x==='string') as string[]:[];
  const risks=Array.isArray(course.summary?.risks)?course.summary.risks.filter((x:unknown)=>typeof x==='string') as string[]:[];
  return <>
    <Link className="v3-course-ref" href="/v3/courses">课程目录</Link>
    <header className="v3-module-heading"><h1>{displayCode}</h1><p>{courseTitle}</p></header>
    {course.summary&&<details className="v3-fold"><summary>课程摘要</summary><div><p>{course.summary.text}</p>
      {priorities.length>0&&<ul>{priorities.map((x,i)=><li key={i}>{x}</li>)}</ul>}
      {risks.length>0&&<ul>{risks.map((x,i)=><li key={i}>{x}</li>)}</ul>}
      {course.summary.aiAvailable&&<MiniAiFeedback sourceType="course-summary" sourceId={course.course.id} metadata={{updatedAt:course.summary.updatedAt}}/>}
    </div></details>}
    <div className="v3-ledger"><section><h2>课程作业 <small>{current.length}</small></h2>
      <ul>{current.map(task=><Task key={task.id} task={task} timezone={timezone}/>)}</ul>{!current.length&&<p>没有待处理的课程作业。</p>}
      {completed.length>0&&<details className="v3-fold"><summary>已完成（{completed.length}）</summary>
        <ul>{completed.map(task=><Task key={task.id} task={task} timezone={timezone}/>)}</ul></details>}
    </section></div>
    <CourseLibrary sources={course.sources} timezone={timezone}/>
  </>;
}
