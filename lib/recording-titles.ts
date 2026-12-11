import type {Pool} from 'pg';
import {z} from 'zod';
import type {Recording,RecordingCatalog} from './recording-catalog.ts';
import {kernelPool} from './kernel/db.ts';

type TitleRow={recording_id:string;display_title:string;previous_titles:string[]};
export const recordingTitleInput=z.object({
  title:z.string().trim().min(1).max(200).refine(title=>!/\p{Cc}/u.test(title)),
}).strict();

export function withRecordingTitle(recording:Recording,row:TitleRow):Recording {
  return {...recording,originalTitle:recording.originalTitle??recording.title,
    title:row.display_title,previousTitles:row.previous_titles};
}

export async function readRecordingTitles(owner:string,catalog:RecordingCatalog,db?:Pick<Pool,'query'>) {
  if (!catalog.recordings.length || (!db && !process.env.KERNEL_DATABASE_URL)) return catalog;
  const {rows}=await (db??kernelPool()).query<TitleRow>(
    'SELECT recording_id,display_title,previous_titles FROM recording_titles WHERE owner_id=$1 AND recording_id=ANY($2::text[])',
    [owner,catalog.recordings.map(recording=>recording.id)]);
  const titles=new Map(rows.map(row=>[row.recording_id,row]));
  return {...catalog,recordings:catalog.recordings.map(recording=>{
    const row=titles.get(recording.id);
    return row ? withRecordingTitle(recording,row) : recording;
  })};
}

export async function saveRecordingTitle(owner:string,recording:Recording,title:string,db:Pick<Pool,'query'>=kernelPool()) {
  const {rows}=await db.query<TitleRow>(`
    INSERT INTO recording_titles(owner_id,recording_id,display_title,previous_titles) VALUES ($1,$2,$3,ARRAY[$4::text])
    ON CONFLICT (owner_id,recording_id) DO UPDATE SET
      previous_titles=CASE
        WHEN recording_titles.display_title=EXCLUDED.display_title
          OR recording_titles.display_title=ANY(recording_titles.previous_titles)
        THEN recording_titles.previous_titles
        ELSE array_append(recording_titles.previous_titles,recording_titles.display_title)
      END,
      display_title=EXCLUDED.display_title,
      updated_at=CASE WHEN recording_titles.display_title=EXCLUDED.display_title
        THEN recording_titles.updated_at ELSE now() END
    RETURNING recording_id,display_title,previous_titles`,[owner,recording.id,title,recording.originalTitle??recording.title]);
  return withRecordingTitle(recording,rows[0]);
}
