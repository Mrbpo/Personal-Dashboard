import { createHash, randomBytes, randomUUID, scrypt, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';
import { database } from './database.ts';
import { ownerPasswordError } from './owner-password.ts';
import { viewerPrefix } from './module-permissions.ts';
import { viewerPasswordLookup } from './service-vault.ts';

const derive = promisify(scrypt);
const lifetime = 30 * 24 * 60 * 60 * 1000;
type Account = { id: string; name: string; role: 'recording_viewer' };
const digest = (token: string) => createHash('sha256').update(token).digest('hex');

export async function listAccounts() {
  return (await database.prepare('SELECT id,name,role FROM access_accounts ORDER BY name').all<Account>()).results;
}
export async function passwordAssigned(password: string) {
  return !!await database.prepare('SELECT id FROM access_accounts WHERE password_lookup=?').bind(viewerPasswordLookup(password)).first();
}
export async function addViewer(name: string, password: string) {
  const error = ownerPasswordError(password);
  if (error) throw new Error(error);
  name = name.trim();
  if (!name || name.length > 64) throw new Error('账号名称需为 1–64 个字符');
  const salt = randomBytes(16).toString('hex');
  const hash = (await derive(password, salt, 32) as Buffer).toString('hex');
  const result = await database.prepare("INSERT INTO access_accounts(id,name,role,password_lookup,password_hash) VALUES(?,?,'recording_viewer',?,?) ON CONFLICT DO NOTHING")
    .bind(randomUUID(), name, viewerPasswordLookup(password), salt + '.' + hash).run();
  if (!result.rowsAffected) throw new Error('名称或密码已被使用');
}
export async function startViewerSession(password: string) {
  const row = await database.prepare('SELECT id,password_hash FROM access_accounts WHERE password_lookup=?')
    .bind(viewerPasswordLookup(password)).first<{id:string;password_hash:string}>();
  if (!row) return null;
  const [salt, hash] = row.password_hash.split('.');
  if (!timingSafeEqual(await derive(password, salt, 32) as Buffer, Buffer.from(hash,'hex'))) return null;
  const token = viewerPrefix + randomBytes(32).toString('hex');
  const now = Date.now();
  const results = await database.batch([
    database.prepare('DELETE FROM access_sessions WHERE expires_at<=?').bind(now),
    database.prepare('INSERT INTO access_sessions(token_hash,account_id,expires_at) SELECT ?,id,? FROM access_accounts WHERE id=?')
      .bind(digest(token), now + lifetime, row.id),
  ]);
  return results[1].rowsAffected ? token : null;
}
export async function sessionAccount(token?: string) {
  if (!token || !/^viewer\.[0-9a-f]{64}$/.test(token)) return null;
  return database.prepare('SELECT a.id,a.name,a.role FROM access_sessions s JOIN access_accounts a ON a.id=s.account_id WHERE s.token_hash=? AND s.expires_at>?')
    .bind(digest(token), Date.now()).first<Account>();
}
export async function endViewerSession(token: string) {
  await database.prepare('DELETE FROM access_sessions WHERE token_hash=?').bind(digest(token)).run();
}
export async function removeViewer(id: string) {
  await database.batch([database.prepare('DELETE FROM access_sessions WHERE account_id=?').bind(id),
    database.prepare('DELETE FROM access_accounts WHERE id=?').bind(id)]);
}
