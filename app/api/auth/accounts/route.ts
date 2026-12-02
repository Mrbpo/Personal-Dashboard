import { requireOwnerApi, verifyOwnerAccessKey } from '@/lib/authz';
import { addViewer, listAccounts, removeViewer } from '@/lib/access-accounts';
import { sameOrigin } from '@/lib/service-vault';

export async function GET() {
  const denied = await requireOwnerApi();
  return denied ?? Response.json({accounts:await listAccounts()},{headers:{'Cache-Control':'private, no-store'}});
}

async function change(request: Request, remove: boolean) {
  const denied = await requireOwnerApi();
  if (denied) return denied;
  if (!sameOrigin(request)) return new Response(null,{status:403});
  if (Number(request.headers.get('content-length'))>4096) return new Response(null,{status:413});
  const body = await request.json().catch(()=>null);
  if (remove) {
    if (typeof body?.id !== 'string' || body.id.length !== 36) return new Response(null,{status:400});
    await removeViewer(body.id);
  } else {
    if (typeof body?.name !== 'string' || typeof body.password !== 'string' || body.password.length > 256)
      return Response.json({error:'请输入名称和密码'},{status:400});
    if (verifyOwnerAccessKey(body.password)) return Response.json({error:'密码已被使用'},{status:409});
    try { await addViewer(body.name,body.password); }
    catch (error) {
      const message = error instanceof Error && /^[\u3400-\u9fff]/.test(error.message) ? error.message : '账号创建失败';
      return Response.json({error:message},{status:400});
    }
  }
  return Response.json({ok:true});
}
export const POST = (request: Request) => change(request,false);
export const DELETE = (request: Request) => change(request,true);
