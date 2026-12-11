import Link from 'next/link';
import {PageFrame} from '@/components/page-frame';
import {RecordingPlayer} from '@/components/recording-player';
import {RecordingSyncControl} from '@/components/recording-sync-control';
import {requireOwnerPage} from '@/lib/authz';
import {parseRecordingLink,recordingLink} from '@/lib/recording-links';

export const dynamic='force-dynamic';

export default async function Page({searchParams}:{searchParams:Promise<Record<string,string|string[]|undefined>>}) {
  const {authorized}=await requireOwnerPage('/recordings');
  const query=await searchParams;
  const field=(key:string)=>typeof query[key]==='string' ? query[key] : null;
  const target=parseRecordingLink(field('id'),field('view'),field('t'));
  const loginHref=target ? '/login?returnTo='+encodeURIComponent(recordingLink(target)) : '/login';
  return <PageFrame eyebrow="COURSE RECORDINGS" title="课程录像">
    {authorized?<><RecordingSyncControl/><RecordingPlayer/></>:<Link href={loginHref}>请先登录</Link>}
  </PageFrame>;
}
