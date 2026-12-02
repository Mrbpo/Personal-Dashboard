import {redirect} from 'next/navigation';
import {PageFrame} from '@/components/page-frame';
import {RecordingPlayer} from '@/components/recording-player';
import {RecordingSyncControl} from '@/components/recording-sync-control';
import {recordingAccess} from '@/lib/recording-access';

export const dynamic='force-dynamic';

export default async function Page() {
  const role=await recordingAccess('/recordings','GET').catch(error=>{
    if(error instanceof Error && error.message==='UNAUTHORIZED') redirect('/login');
    throw error;
  });
  if(role==='recording_viewer') return <main className="mx-auto max-w-[1480px] p-5">
    <header className="mb-4 flex items-center justify-between"><h1 className="text-2xl font-semibold">课程录像</h1>
      <form action="/api/auth/logout" method="post"><button type="submit">退出登录</button></form></header>
    <RecordingPlayer canManage={false}/>
  </main>;
  return <PageFrame eyebrow="COURSE RECORDINGS" title="课程录像">
    <RecordingSyncControl/><RecordingPlayer/>
  </PageFrame>;
}
