import Link from 'next/link';
import {Download} from 'lucide-react';
import {previewDocument} from '@/lib/library';
import {studyAnswerBackend} from '@/lib/study-answer';
import {getPdfFormulaReparseStatus} from '@/lib/pdf-formula-reparse';
import {PdfReaderShell} from '@/components/pdf-reader-shell';
import {PdfFormulaReparse} from '@/components/pdf-formula-reparse';
import {LibraryStudyPanel} from '@/components/library-study-panel';
import {MiniAiFeedback} from '@/components/mini-ai-feedback';

export async function DocumentReader({ownerId,id,page}:{ownerId:string;id:string;page?:string|string[]}) {
  const preview=await previewDocument(ownerId,id).catch(()=>null);
  if(!preview) return <><header className="v3-module-heading"><h1>无法打开资料</h1></header>
    <p>资料可能已移除或暂时不可用。</p><Link className="v3-text-action" href="/v3/library">返回资料库</Link></>;
  const {document,text,pages}=preview;
  const pdf=document.mime==='application/pdf';
  const url='/api/library/'+encodeURIComponent(id), previewUrl=url+'?preview=1';
  const initialPage=typeof page==='string'&&/^[1-9]\d*$/.test(page)&&Number.isSafeInteger(Number(page))?Number(page):1;
  const status=pdf?await getPdfFormulaReparseStatus(ownerId,id):null;
  return <>
    <Link className="v3-course-ref" href="/v3/library">资料库</Link>
    <header className="v3-module-heading"><h1>{document.name}</h1><a className="v3-text-action" href={url}><Download size={16}/> 下载原件</a></header>
    {pdf?<><PdfReaderShell source={previewUrl} name={document.name} documentId={document.id} initialPage={initialPage}/>
      {process.env.STUDY_FACTS_ONLY!=='true'&&studyAnswerBackend()==='kernel'&&<LibraryStudyPanel basePath="/v3" initialDocumentIds={[document.id]} embedded/>}
      <details className="v3-fold" id="text-version"><summary>文字转写（{pages.length} 页）</summary><div>
        {status&&<PdfFormulaReparse documentId={id} initialStatus={status}/>}
        {pages.length?<><div className="v3-transcription">{pages.map(item=><article key={item.page}><h2>{item.locator}</h2>
          <pre>{item.text}</pre></article>)}</div><MiniAiFeedback sourceType="library-extraction" sourceId={document.id} metadata={{parser:'pdf-text'}}/></>:<p>文字转写尚未就绪。</p>}
      </div></details>
    </>:document.mime.startsWith('image/')?<img className="v3-document-image" src={previewUrl} alt={document.name}/>:text?<div className="v3-transcription"><pre>{text}</pre></div>:<p>此文件暂无正文预览，可下载原件。</p>}
  </>;
}
