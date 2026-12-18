import { describe, it, expect } from 'vitest';
import {
  AREAS,
  areaLabel,
  auditQueryString,
  describeChange,
  formatValue,
  formatWhen,
  humanize,
  istDayRange,
} from '../changeHistory';

describe('change history labels (#611)', () => {
  it('names every area the backend records, with app settings admin-only', () => {
    expect(AREAS.map((a) => a.scope).sort()).toEqual([
      'AppSetting', 'DfmRule', 'EngineSetting', 'Infill', 'Machine', 'MachineMaterial', 'Material',
      'ParameterSet', 'PostProcessingCharge', 'Precision', 'Process', 'ProcessParameter',
    ]);
    expect(AREAS.filter((a) => a.adminOnly).map((a) => a.scope)).toEqual(['AppSetting']);
    expect(areaLabel('MachineMaterial')).toBe('Material × machine rates');
  });

  it('turns field and setting names into words', () => {
    expect(humanize('pricePerGram')).toBe('Price per gram');
    expect(humanize('DEFAULT_MARGIN_PERCENT')).toBe('Default margin percent');
    expect(humanize('production_handoff_email')).toBe('Production handoff email');
  });

  it('splits a material update into the material and the field, with units', () => {
    expect(describeChange({ scope: 'Material', key: 'PLA.pricePerGram', oldValue: 5, newValue: 7 }, 'update'))
      .toMatchObject({ item: 'PLA', field: 'Price per gram (₹)' });
  });

  it('keeps a record name with a dot whole', () => {
    expect(describeChange({ scope: 'Material', key: 'PETG 1.75', oldValue: null, newValue: {} }, 'create'))
      .toMatchObject({ item: 'PETG 1.75', field: null });
    expect(describeChange({ scope: 'Material', key: 'PETG 1.75.marginPercent', oldValue: 1, newValue: 2 }, 'update'))
      .toMatchObject({ item: 'PETG 1.75', field: 'Margin (%)' });
  });

  it('shows machine rates by machine and material name, not ids', () => {
    const names = { m1: 'Julia Pro', mat1: 'PLA' };
    expect(describeChange({ scope: 'MachineMaterial', key: 'm1.mat1.costPerHourOverride', oldValue: 80, newValue: 95 }, 'update', names))
      .toMatchObject({ item: 'Julia Pro · PLA', field: 'Cost per hour (₹)' });
    expect(describeChange({ scope: 'MachineMaterial', key: 'm1.gone', oldValue: 1, newValue: null }, 'delete', names).item)
      .toBe('Julia Pro · Unknown');
  });

  it('labels settings, process parameters and DFM rules', () => {
    expect(describeChange({ scope: 'EngineSetting', key: 'DFM_MIN_SCORE', oldValue: 50, newValue: 60 }, 'update'))
      .toMatchObject({ item: 'Dfm min score', field: null });
    expect(describeChange({ scope: 'ProcessParameter', key: 'FDM.SUPPORT_COST_FACTOR', oldValue: 1, newValue: 2 }, 'update'))
      .toMatchObject({ item: 'FDM · Support cost factor', field: null });
    expect(describeChange({ scope: 'DfmRule', key: 'FDM.overhang.threshold', oldValue: 45, newValue: 60 }, 'update'))
      .toMatchObject({ item: 'FDM · Overhang', field: 'Threshold' });
    expect(describeChange({ scope: 'AppSetting', key: 'production_handoff_email', oldValue: 'a', newValue: 'b' }, 'update'))
      .toMatchObject({ item: 'Production handoff email', field: null });
  });

  it('formats recorded values without raw field names', () => {
    expect(formatValue(null)).toBe('—');
    expect(formatValue(true)).toBe('Yes');
    expect(formatValue(1234.5)).toBe('1,234.5');
    expect(formatValue({ pricePerGram: 5, description: null, isActive: true }))
      .toBe('Price per gram (₹): 5 · Active: Yes');
    expect(formatValue({ pricePerGram: 5 })).not.toContain('pricePerGram');
  });

  it('shows ids by name, never the id (machine process)', () => {
    const names = { 'p-fdm': 'FDM', 'p-sla': 'SLA' };
    expect(formatValue({ name: 'Julia Pro', processId: 'p-fdm', costPerHour: 80 }, names))
      .toBe('Name: Julia Pro · Process: FDM · Cost per hour (₹): 80');
    const label = describeChange({ scope: 'Machine', key: 'Julia Pro.processId', oldValue: 'p-fdm', newValue: 'p-sla' }, 'update');
    expect(label).toEqual({ item: 'Julia Pro', field: 'Process', rawField: 'processId' });
    expect(formatValue('p-fdm', names, label.rawField)).toBe('FDM');
    expect(formatValue('p-gone', names, label.rawField)).toBe('Unknown');
    // A plain string field is left alone.
    expect(formatValue('PLA', names, 'name')).toBe('PLA');
  });

  it('shows times in India time', () => {
    // 05:12 UTC is 10:42 IST.
    expect(formatWhen('2026-12-16T05:12:00Z')).toBe('16 Dec 2026, 10:42');
  });

  it('includes both picked days in full, as India days', () => {
    expect(istDayRange('2026-12-01', '2026-12-31')).toEqual({
      from: '2026-12-01T00:00:00+05:30',
      to: '2027-01-01T00:00:00+05:30',
    });
    expect(istDayRange()).toEqual({});
  });

  it('builds the API query with the cursor and filters', () => {
    const qs = new URLSearchParams(auditQueryString({ scope: 'Material', fromDay: '2026-12-01' }, 'abc', 50));
    expect(qs.get('scope')).toBe('Material');
    expect(qs.get('from')).toBe('2026-12-01T00:00:00+05:30');
    expect(qs.get('to')).toBeNull();
    expect(qs.get('before')).toBe('abc');
    expect(qs.get('limit')).toBe('50');
  });
});
