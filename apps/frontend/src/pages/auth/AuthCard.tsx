import type { ReactNode } from 'react';
import { BrandLogo } from '@/components/layout/BrandLogo';

/** The centred card the forgot / reset password pages share. */
export function AuthCard({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-[calc(100vh-64px)] flex-col justify-center px-4 py-12">
      <div className="mx-auto w-full max-w-md">
        <div className="mb-6 flex justify-center"><BrandLogo /></div>
        <h1 className="text-center text-2xl font-bold tracking-tight text-foreground">{title}</h1>
        {subtitle && <p className="mt-2 text-center text-sm text-muted-foreground">{subtitle}</p>}
        <div className="mt-8 rounded-md border border-border bg-card p-6 shadow-sm sm:p-8">{children}</div>
      </div>
    </div>
  );
}
