import {apiOwner,apiError} from '@/lib/api-guard';
import {assertRecordingOwner,readRecordingManifest,buildRecordingCatalog} from '@/lib/recording-catalog';
import {recordingTargetConfig} from '@/lib/recording-storage';
import {listCourseSettings} from '@/lib/repository';
import {readRecordingTitles} from '@/lib/recording-titles';
import {matchesRecordingTitle} from '@/lib/recording-links';
export const runtime='nodejs';
export const dynamic='force-dynamic';
export async function GET(request:Request){
 try{
  const owner=await apiOwner(request);
  assertRecordingOwner(owner);
  const config=recordingTargetConfig();
  const [manifest,courses]=await Promise.all([readRecordingManifest(),listCourseSettings().catch(()=>[])]);
  const names=new Map(courses.map(c=>[c.id,[c.code,c.name].filter(Boolean).join(' · ')]));
  const {catalog}=buildRecordingCatalog(manifest,config,names);
  // Archive playback remains available during a metadata database outage or staged migration.
  const titled=await readRecordingTitles(owner,catalog).catch(()=>catalog);
  const query=new URL(request.url).searchParams.get('q')?.trim().toLocaleLowerCase();
  const result=query?{...titled,recordings:titled.recordings.filter(recording=>
    matchesRecordingTitle(recording,names.get(recording.courseId)??`课程 ${recording.courseId}`,query))}:titled;
  return Response.json(result,{headers:{'Cache-Control':'private, no-store'}});
 }catch(error){
  const response=apiError(error);
  return response.status===400?new Response(response.body,{status:503,headers:response.headers}):response;
 }
}
