import type {Recording, RecordingCatalog} from './recording-catalog.ts';

export const recordingIdPattern = /^[a-f0-9]{64}$/;
export type RecordingLink = {recordingId:string; viewId?:string; time:number};

export function parseRecordingLink(recordingId:string|null, viewId:string|null, time:string|null):RecordingLink|null {
  if (!recordingId || !recordingIdPattern.test(recordingId) || (viewId !== null && !recordingIdPattern.test(viewId))) return null;
  if (time !== null && !/^\d{1,8}(?:\.\d{1,3})?$/.test(time)) return null;
  return {recordingId, ...(viewId ? {viewId} : {}), time:time === null ? 0 : Number(time)};
}

export function recordingLink({recordingId, viewId, time}:RecordingLink):string {
  const params = new URLSearchParams({id:recordingId});
  if (viewId) params.set('view',viewId);
  if (time > 0) params.set('t',time.toFixed(3).replace(/\.?0+$/,''));
  return `/recordings?${params}`;
}

export function recordingLoginDestination(value:string|null):string|null {
  if (!value?.startsWith('/recordings?') || value.length > 256) return null;
  const params = new URLSearchParams(value.slice('/recordings?'.length));
  const link = parseRecordingLink(params.get('id'),params.get('view'),params.get('t'));
  return link ? recordingLink(link) : null;
}

export function selectLinkedRecording(catalog:RecordingCatalog, link:RecordingLink) {
  const recording = catalog.recordings.find(item=>item.id===link.recordingId);
  const view = link.viewId ? recording?.views.find(item=>item.id===link.viewId) : recording?.views[0];
  return recording && view ? {recordingId:recording.id,viewId:view.id} : null;
}

export function matchesRecordingTitle(recording:Recording, courseName:string, query:string):boolean {
  return !query || [recording.title,recording.originalTitle,...(recording.previousTitles??[])]
    .some(value=>value && `${value} ${courseName}`.toLocaleLowerCase().includes(query));
}
