import { siteName } from '@/lib/site-brand';
import type { Metadata } from 'next';
import { AtlasShell } from '@/components/v3/atlas-shell';
import './atlas.css';

export const metadata: Metadata = { title: { default: siteName, template: `%s · ${siteName}` }, robots: { index:false, follow:false } };

export default function AtlasLayout({children}:{children:React.ReactNode}) {
  return <AtlasShell>{children}</AtlasShell>;
}
