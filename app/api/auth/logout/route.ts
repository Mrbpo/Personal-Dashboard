import { cookies } from 'next/headers';
import { endViewerSession } from '@/lib/access-accounts';
import { sessionCookie, viewerPrefix } from '@/lib/module-permissions';
import { sameOrigin } from '@/lib/service-vault';

export async function POST(request: Request) {
  if (!sameOrigin(request)) return new Response(null,{status:403});
  const jar = await cookies();
  const token = jar.get(sessionCookie)?.value;
  if (token?.startsWith(viewerPrefix)) await endViewerSession(token);
  jar.delete(sessionCookie);
  return new Response(null,{status:303,headers:{Location:'/login','Cache-Control':'no-store'}});
}
