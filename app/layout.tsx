import { siteName } from '@/lib/site-brand';
import type { Metadata } from "next";
import "./theme.css";
import { WebMcpTools } from "@/components/webmcp-tools";
import { cookies } from 'next/headers';
import { sessionCookie, viewerPrefix } from '@/lib/module-permissions';

export const metadata: Metadata = {
  title: siteName,
  applicationName: siteName,
  description: "私人课程资料、日程、任务与 AI 服务总览。",
  icons: {
    icon: "/favicon.svg",
    shortcut: "/favicon.svg",
  },
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const viewer = (await cookies()).get(sessionCookie)?.value.startsWith(viewerPrefix);
  return (
    <html lang="zh-CN">
      <body className="antialiased">{children}{!viewer && <WebMcpTools />}</body>
    </html>
  );
}
