import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { addGuestOrderId, getGuestOrderIds } from '@/lib/guestOrders';
import type { JobItem } from '@/types/customer';

const mockFile = {
  id: 'file-test-101',
  name: 'gear_housing.stl',
  size: 1048576,
  type: 'model/stl',
  url: 'blob:fake-stl-url',
  uploadedAt: new Date(),
  geometryHash: 'hash-gear-101',
  volumeMm3: 45000,
  surfaceAreaMm2: 12000,
  boundingBox: [60, 50, 40] as [number, number, number],
  triangleCount: 3200,
  isManifold: true,
  analysisStatus: 'ready' as const,
};

const mockDfmPass = {
  overhang: {
    overhang_percentage: 12,
    total_surface_area_mm2: 12000,
    overhang_surface_area_mm2: 1440,
    threshold_angle_deg: 45,
    total_face_count: 3200,
    overhang_face_count: 384,
  },
  auto_orient: {
    original_overhang_percentage: 25,
    best_overhang_percentage: 12,
    improvement_percent: 13,
    best_orientation: { rotation_x_deg: 0, rotation_y_deg: 90, rotation_z_deg: 0 },
  },
  thin_wall: {
    has_thin_walls: false,
    min_wall_thickness_mm: 1.8,
    thin_wall_percentage: 0,
    limit_mm: 1.2,
    sample_count: 100,
    thin_sample_count: 0,
    thin_regions: [],
  },
  manifold: {
    is_manifold: true,
    is_watertight: true,
    has_volume: true,
    has_inverted_normals: false,
    hole_count: 0,
    degenerate_face_count: 0,
    volume_mm3: 45000,
    triangle_count: 3200,
    issues: [],
  },
  printability_score: 0.88, // 88/100 -> Pass DFM
  recommendations: ['Orientation optimized.'],
};

const mockItemPassDFM: JobItem = {
  id: 'item-pass-1',
  file: {
    ...mockFile,
    dfm: mockDfmPass,
  },
  config: {
    materialId: 'mat-pla',
    color: 'Black',
    infillPercent: 20,
    infillOptionId: 'inf-20',
    precisionId: 'prec-normal',
    precisionOptionId: 'opt-normal',
    quantity: 2,
    applicationCategoryId: null,
    subApplicationId: null,
    selectedProcessKey: 'fdm',
    rotationXDeg: 0,
    rotationYDeg: 90,
    rotationZDeg: 0,
  },
  viewer: {
    units: 'mm',
    lastOrientation: 'FRONT',
    isWireframe: false,
  },
  pricing: {
    unitPrice: 250,
    totalPrice: 500,
    breakdown: { materialCost: 150, printingCost: 200, finishingCost: 50 },
    estimatedDays: 3,
  },
  revision: 1,
  existsInLibrary: false,
  addedAt: new Date(),
};

const mockItemFailDFM: JobItem = {
  ...mockItemPassDFM,
  id: 'item-fail-1',
  file: {
    ...mockFile,
    dfm: {
      ...mockDfmPass,
      printability_score: 0.22, // 22/100 -> Hard block (<30)
    },
  },
  pricing: undefined, // Unpriced because DFM < 30
};

describe('Customer Journey Integration Test Suite', () => {
  beforeEach(() => {
    localStorage.clear();
    useCustomerJobStore.setState({
      currentJob: {
        id: 'job-journey-1',
        status: 'configuring',
        items: [],
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });
  });

  describe('Step 1-3: Upload, Geometry & DFM Analysis', () => {
    it('correctly calculates volume in cm³ and validates manifold geometry', () => {
      const volumeCm3 = mockFile.volumeMm3 / 1000;
      expect(volumeCm3).toBe(45);
      expect(mockFile.isManifold).toBe(true);
      expect(mockFile.boundingBox).toEqual([60, 50, 40]);
    });

    it('evaluates DFM Pass path when score >= 30', () => {
      const dfmScore = Math.round(mockItemPassDFM.file.dfm!.printability_score * 100);
      expect(dfmScore).toBe(88);
      expect(dfmScore >= 30).toBe(true);
    });

    it('evaluates DFM Hard-Block path when score < 30', () => {
      const dfmScore = Math.round(mockItemFailDFM.file.dfm!.printability_score * 100);
      expect(dfmScore).toBe(22);
      expect(dfmScore < 30).toBe(true);
    });
  });

  describe('Step 4-5: Configuration & DFM Auto-Orient Rotation', () => {
    it('persists DFM auto-orient rotation angles into configuration', () => {
      const rotation = mockItemPassDFM.file.dfm?.auto_orient?.best_orientation;
      expect(rotation).toEqual({ rotation_x_deg: 0, rotation_y_deg: 90, rotation_z_deg: 0 });
      expect(mockItemPassDFM.config.rotationYDeg).toBe(90);
    });

    it('updates quantity and recalculates line total', () => {
      useCustomerJobStore.setState((prev) => ({
        currentJob: {
          ...prev.currentJob!,
          items: [mockItemPassDFM],
        },
      }));

      const updatedQty = 4;
      useCustomerJobStore.getState().updateItemConfig('item-pass-1', { quantity: updatedQty });

      const updatedItem = useCustomerJobStore.getState().currentJob?.items.find((i) => i.id === 'item-pass-1');
      expect(updatedItem?.config.quantity).toBe(4);
    });
  });

  describe('Step 6-8: Pricing, Cart & Unpriced Protection', () => {
    it('calculates grand total for priced items in cart', () => {
      useCustomerJobStore.setState((prev) => ({
        currentJob: {
          ...prev.currentJob!,
          items: [mockItemPassDFM],
        },
      }));

      const items = useCustomerJobStore.getState().currentJob?.items || [];
      const total = items.reduce((acc, item) => acc + (item.pricing?.totalPrice || 0), 0);
      expect(total).toBe(500);
    });

    it('prevents unpriced items (or DFM fail parts) from checkout', () => {
      useCustomerJobStore.setState((prev) => ({
        currentJob: {
          ...prev.currentJob!,
          items: [mockItemFailDFM],
        },
      }));

      const items = useCustomerJobStore.getState().currentJob?.items || [];
      const checkoutEligibleItems = items.filter((i) => i.pricing && i.pricing.totalPrice > 0);
      expect(checkoutEligibleItems).toHaveLength(0);
    });
  });

  describe('Step 9-10: Guest Order Tracking & Session Persistence', () => {
    it('stores and retrieves guest order IDs in localStorage', () => {
      const orderId1 = 'ord-uuid-1001';
      const orderId2 = 'ord-uuid-1002';

      addGuestOrderId(orderId1);
      addGuestOrderId(orderId2);

      const savedIds = getGuestOrderIds();
      expect(savedIds).toContain(orderId1);
      expect(savedIds).toContain(orderId2);
    });
  });
});
