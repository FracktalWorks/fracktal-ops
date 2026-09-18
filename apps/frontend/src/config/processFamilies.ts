/**
 * The 7 process families the pricing engine actually knows how to cost
 * (apps/backend/prisma/schema.prisma's ProcessFamily enum) — single shared
 * source for every place that used to hardcode this list separately
 * (InternalMachines/InternalMaterials's family picker, InternalEngine's
 * process identity editor and add-process form).
 */
export interface ProcessFamilyOption {
  value: string;
  label: string;
}

export const PROCESS_FAMILIES: ProcessFamilyOption[] = [
  { value: 'fdm', label: 'FDM (Fused Deposition Modeling)' },
  { value: 'sla', label: 'SLA (Stereolithography)' },
  { value: 'dlp', label: 'DLP (Digital Light Processing)' },
  { value: 'sls', label: 'SLS (Selective Laser Sintering)' },
  { value: 'mjf', label: 'MJF (Multi Jet Fusion)' },
  { value: 'polyjet', label: 'PolyJet' },
  { value: 'vacuum_casting', label: 'Vacuum Casting' },
];

export function processFamilyLabel(value: string): string {
  return PROCESS_FAMILIES.find((f) => f.value === value)?.label ?? value;
}
