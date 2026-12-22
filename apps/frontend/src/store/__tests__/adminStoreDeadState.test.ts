import { describe, it, expect } from 'vitest';
import { useAdminStore } from '../adminStore';

describe('admin store drops the removed local-only state (#585, #602)', () => {
  it('no longer has settings or generic materials', () => {
    const state = useAdminStore.getState() as unknown as Record<string, unknown>;
    for (const key of ['settings', 'updateSettings', 'genericMaterials', 'addGenericMaterial',
      'updateGenericMaterial', 'deleteGenericMaterial']) {
      expect(state).not.toHaveProperty(key);
    }
  });

  it('a browser that saved them gets them removed, keeping everything else', async () => {
    const migrate = useAdminStore.persist.getOptions().migrate!;
    const saved = {
      settings: { companyName: 'Old', defaultTaxRate: 12 },
      genericMaterials: [{ id: 'g1', name: 'Mystery' }],
      materials: [{ id: 'm1', name: 'PLA' }],
    };
    const migrated = (await migrate(saved, 0)) as unknown as Record<string, unknown>;
    expect(migrated).not.toHaveProperty('settings');
    expect(migrated).not.toHaveProperty('genericMaterials');
    expect(migrated.materials).toEqual([{ id: 'm1', name: 'PLA' }]);
    expect(useAdminStore.persist.getOptions().version).toBe(1);
  });
});
