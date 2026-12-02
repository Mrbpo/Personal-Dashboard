import { cookies } from 'next/headers';
import { getCurrentOwner } from './authz';
import { sessionAccount } from './access-accounts';
import { permits, routePermission, sessionCookie } from './module-permissions';
import { assertRecordingOwner } from './recording-catalog';

export async function recordingAccess(path: string, method: string) {
  const owner = await getCurrentOwner();
  if (owner) {
    assertRecordingOwner(owner.userId);
    return 'owner' as const;
  }
  const account = await sessionAccount((await cookies()).get(sessionCookie)?.value);
  if (!account) throw new Error('UNAUTHORIZED');
  // Viewer accounts delegate the single local owner's archive; honor its existing owner binding.
  assertRecordingOwner('local-owner');
  if (!permits(account.role, routePermission(path, method))) throw new Error('FORBIDDEN');
  return account.role;
}
