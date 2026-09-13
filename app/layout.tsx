import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "通识选课手册 · 西交",
  description: "结合课程余量、时间和培养方案生成西交通识课志愿方案。",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
