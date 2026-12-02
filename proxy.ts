import { NextRequest, NextResponse } from 'next/server';
import { permits, routePermission, sessionCookie, viewerPrefix } from './lib/module-permissions';

// An early deny for restricted sessions. Every permitted data handler still validates the session.
export function proxy(request: NextRequest) {
  if (!request.cookies.get(sessionCookie)?.value.startsWith(viewerPrefix)) return NextResponse.next();
  const path = request.nextUrl.pathname;
  const read = ['GET','HEAD'].includes(request.method);
  if (read && (path === '/' || path === '/uiv2/recordings')) {
    const url = request.nextUrl.clone();
    url.pathname = '/recordings'; url.search = '';
    return NextResponse.redirect(url);
  }
  if ((read && (path === '/login' || path === '/favicon.svg' || path.startsWith('/_next/static/') || path.startsWith('/assets/'))) ||
      (request.method === 'POST' && ['/api/auth/login','/api/auth/logout'].includes(path)) ||
      permits('recording_viewer', routePermission(path,request.method))) return NextResponse.next();
  return NextResponse.json({error:'此账号无权访问该模块'}, {status:403,headers:{'Cache-Control':'private, no-store'}});
}
