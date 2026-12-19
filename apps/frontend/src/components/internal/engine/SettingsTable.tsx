import { SectionCard, ValueCell } from '@/components/internal/engine/EnginePrimitives';
import type { EngineSetting } from '@/components/internal/engine/types';

interface SettingsTableProps {
  title: string;
  note: string;
  keyHeader: string;
  settings: EngineSetting[];
  onSaveSetting: (key: string, value: number) => Promise<void>;
}

export function SettingsTable({
  title,
  note,
  keyHeader,
  settings,
  onSaveSetting,
}: SettingsTableProps) {
  return (
    <SectionCard title={title} note={note}>
      <table className="w-full">
        <thead>
          <tr className="border-b border-border bg-muted/50 text-left text-xs font-medium uppercase tracking-wider text-muted-foreground">
            <th className="px-6 py-3">{keyHeader}</th>
            <th className="px-6 py-3">Value</th>
            <th className="px-6 py-3">Unit</th>
            <th className="px-6 py-3">Description</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {settings.map((s) => (
            <tr key={s.id} className="hover:bg-muted/30">
              <td className="px-6 py-3 font-mono text-sm text-foreground">{s.key}</td>
              <td className="px-6 py-3">
                <ValueCell
                  value={s.value}
                  min={s.minValue}
                  max={s.maxValue}
                  onSave={(v) => onSaveSetting(s.key, v)}
                />
              </td>
              <td className="px-6 py-3 text-sm text-muted-foreground">{s.unit || '—'}</td>
              <td className="px-6 py-3 text-sm text-muted-foreground max-w-md">{s.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </SectionCard>
  );
}
