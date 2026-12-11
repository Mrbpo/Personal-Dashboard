import {timingSafeEqual} from 'node:crypto';
import {buildRecordingCatalog,readRecordingManifest} from '@/lib/recording-catalog';
import {recordingIdPattern} from '@/lib/recording-links';
import {recordingTargetConfig} from '@/lib/recording-storage';
import {recordingTitleInput,saveRecordingTitle} from '@/lib/recording-titles';

export const runtime='nodejs';
const headers={'Cache-Control':'private, no-store'};
const maxBodyBytes=2048;

export async function PATCH(request:Request,{params}:{params:Promise<{id:string}>}) {
  const expected=process.env.RECORDINGS_TITLE_API_TOKEN;
  const token=request.headers.get('authorization')?.match(/^Bearer ([^\s]+)$/i)?.[1];
  if (!expected || !token || Buffer.byteLength(token)!==Buffer.byteLength(expected)
      || !timingSafeEqual(Buffer.from(token),Buffer.from(expected))) {
    return Response.json({error:'需要有效的录像改名凭据'},{status:401,headers});
  }
  const {id}=await params;
  if (!recordingIdPattern.test(id))return Response.json({error:'录像不存在'},{status:404,headers});
  const reader=request.body?.getReader();
  if (!reader)return Response.json({error:'请输入标题'},{status:400,headers});
  const decoder=new TextDecoder();
  let bytes=0,json='';
  try {
    for (;;) {
      const {done,value}=await reader.read();
      if (done)break;
      bytes+=value.byteLength;
      if (bytes>maxBodyBytes) {
        await reader.cancel();
        return Response.json({error:'请求过大'},{status:413,headers});
      }
      json+=decoder.decode(value,{stream:true});
    }
    json+=decoder.decode();
  } catch {
    return Response.json({error:'无法读取标题'},{status:400,headers});
  } finally {
    reader.releaseLock();
  }
  let payload:unknown;
  try {payload=JSON.parse(json);} catch {return Response.json({error:'请求格式无效'},{status:400,headers});}
  const parsed=recordingTitleInput.safeParse(payload);
  if (!parsed.success)return Response.json({error:'标题须为 1 至 200 字符的单行文字'},{status:400,headers});
  try {
    const {catalog}=buildRecordingCatalog(await readRecordingManifest(),recordingTargetConfig());
    const recording=catalog.recordings.find(item=>item.id===id);
    if (!recording)return Response.json({error:'录像不存在'},{status:404,headers});
    const saved=await saveRecordingTitle(process.env.RECORDINGS_OWNER_ID||'local-owner',recording,parsed.data.title);
    return Response.json(saved,{headers});
  } catch {
    return Response.json({error:'暂时无法保存录像标题'},{status:503,headers});
  }
}
