import type { Metadata } from 'next';
import { AtlasShell } from '@/components/v3/atlas-shell';
import './atlas.css';

export const metadata: Metadata = { title: { default: 'Study Cabinet · 学习手册', template: '%s · Study Cabinet' }, robots: { index:false, follow:false } };

export default function AtlasLayout({children}:{children:React.ReactNode}) {
  return <AtlasShell>{children}</AtlasShell>;
}
