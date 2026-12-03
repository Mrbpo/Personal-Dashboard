export const sessionCookie = 'course_radar_session';
export const viewerPrefix = 'viewer.';
export type AccountRole = 'owner' | 'recording_viewer';

// Read and manage are separate even inside recordings. New modules and routes are private by default.
const modules = ['dashboard','courses','study','library','calendar','tasks','mail','piazza','recordings',
  'files','kernel','vocabulary','sketch','changes','health','settings','hermes','napcat','terminal'] as const;
type Module = typeof modules[number] | 'administration';
type Permission = { module: Module; access: 'read' | 'manage' };

export function routePermission(path: string, method: string): Permission {
  const read = method === 'GET' || method === 'HEAD';
  if (read && (path === '/recordings' || path === '/api/recordings' ||
    /^\/api\/recordings\/[a-f0-9]{64}\/(play|subtitles|guide)$/.test(path))) {
    return { module: 'recordings', access: 'read' };
  }
  const section = path.replace(/^\/(?:api\/v1\/|api\/|uiv2\/)?/, '').split('/')[0] || 'dashboard';
  const module = modules.find(item => item === section) ?? 'administration';
  return {module, access: read && module !== 'recordings' ? 'read' : 'manage'};
}

export function permits(role: AccountRole, permission: Permission) {
  return role === 'owner' || (role === 'recording_viewer' && permission.module === 'recordings' && permission.access === 'read');
}
