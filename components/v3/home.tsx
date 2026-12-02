import Image from 'next/image';
import Link from 'next/link';
import {redirect} from 'next/navigation';
import {ArrowRight, ArrowUpRight, BookOpen, Play} from 'lucide-react';
import {requireOwnerPage} from '@/lib/authz';
import {dashboardData, getSettings} from '@/lib/repository';
import {calendarDay, DUE_WINDOW_DAYS, formatTaskDeadline, OVERDUE_WINDOW_DAYS, taskDeadline} from '@/lib/due-window';
import {conciseTaskAction} from '@/lib/task-presentation';
import {presentCourse} from '@/lib/course-presentation';
import styles from './home.module.css';

type Agenda = Awaited<ReturnType<typeof dashboardData>>;

async function readAgenda(userId: string) {
  const now = Date.now();
  let timezone = 'America/Toronto';
  let agenda: Agenda | null = null;
  try {
    const settings = await getSettings(userId);
    const day = calendarDay(now, settings.timezone);
    timezone = settings.timezone;
    agenda = await dashboardData(day, timezone, now);
  } catch {
    // Keep the workspace navigable if a data source is unavailable.
  }
  return {now, timezone, agenda};
}

export default async function V3Home() {
  const {user,authorized} = await requireOwnerPage('/v3');
  if (!authorized) redirect('/v3/login');
  const {now, timezone, agenda} = await readAgenda(user.userId);
  const overdue = agenda?.tasks.filter(task => taskDeadline(task, timezone, now)?.overdue).length ?? 0;
  const dayLabel = new Intl.DateTimeFormat('zh-CN', {timeZone:timezone,year:'numeric',month:'long',day:'numeric',weekday:'long'}).format(now);
  const tasks = agenda?.tasks ?? [];
  const courses = agenda?.courses ?? [];

  return <main className={styles.home}>
    <section className={styles.spread} aria-labelledby="v3-home-title">
      <div className={styles.lead}>
        <time className={styles.date} dateTime={calendarDay(now, timezone)}>{dayLabel}</time>
        <h1 id="v3-home-title">今日书桌</h1>
        {agenda && <dl className={styles.numbers}>
          <div><dt>未来 {DUE_WINDOW_DAYS} 天待办</dt><dd>{tasks.length - overdue}</dd></div>
          <div data-overdue={overdue > 0}><dt>近一周逾期</dt><dd>{overdue}</dd></div>
        </dl>}
        <div className={styles.shortcuts}>
          <Link href="/v3/library" className={styles.primary}><BookOpen size={17} aria-hidden="true"/>打开资料库</Link>
          <Link href="/v3/recordings" className={styles.secondary}><Play size={16} aria-hidden="true"/>课程录像</Link>
        </div>
      </div>
      <div className={styles.plate}>
        <Image src="/v3-art/hummingbirds.webp" alt="恩斯特·海克尔绘制的蜂鸟博物学图版" fill preload sizes="(max-width: 700px) 96vw, 55vw" unoptimized/>
      </div>
    </section>
    <div className={styles.work}>
      <section aria-labelledby="v3-agenda">
        <header className={styles.sectionTitle}><h2 id="v3-agenda">截止事项</h2>
          <Link href="/v3/tasks">查看全部<ArrowRight size={16} aria-hidden="true"/></Link>
        </header>
        {!agenda ? <p className={styles.empty} role="status">暂时无法读取截止事项。<Link href="/v3/tasks">打开任务列表重试</Link></p> :
          !tasks.length ? <p className={styles.empty}>最近 {OVERDUE_WINDOW_DAYS} 天没有逾期待办，未来 {DUE_WINDOW_DAYS} 天没有待截止事项。</p> :
          <ul className={styles.entries}>{tasks.slice(0,5).map(task => {
            const deadline = taskDeadline(task, timezone, now);
            return <li key={task.id}><Link href={'/v3/courses/'+encodeURIComponent(task.courseId)}>
              <div className={styles.item}><span className={styles.courseCode}>{presentCourse(task.courseCode,task.courseName).displayCode}</span>
                <strong>{conciseTaskAction(task)}</strong></div>
              <div className={styles.when}>{deadline?.overdue && <span>已逾期</span>}
                <time dateTime={task.duePrecision==='date' ? (task.dueDate ?? undefined) : (task.dueAt ?? undefined)}>{formatTaskDeadline(task, timezone)}</time></div>
            </Link></li>;
          })}</ul>}
      </section>
      <section aria-labelledby="v3-courses">
        <header className={styles.sectionTitle}><h2 id="v3-courses">我的课程</h2>
          <Link href="/v3/courses">课程目录<ArrowRight size={16} aria-hidden="true"/></Link>
        </header>
        {!agenda ? <p className={styles.empty}>课程目录暂时无法读取。</p> :
          !courses.length ? <p className={styles.empty}>尚未启用课程。<Link href="/v3/settings">设置课程</Link></p> :
          <ul className={styles.courses}>{courses.slice(0,6).map(course => {
            const info = presentCourse(course.code, course.name);
            return <li key={course.id}><Link href={'/v3/courses/'+encodeURIComponent(course.id)}>
              <div><strong>{info.displayCode}</strong>{info.courseTitle !== info.displayCode && <span>{info.courseTitle}</span>}</div>
              <ArrowUpRight size={18} aria-hidden="true"/>
            </Link></li>;
          })}</ul>}
      </section>
    </div>
    <footer className={styles.credit}><a href="https://commons.wikimedia.org/wiki/File:Haeckel_Trochilidae.jpg" target="_blank" rel="noreferrer">首页插图取自海克尔《自然界的艺术形态》第 99 图版，1904 年。</a></footer>
  </main>;
}
