import { describe, it, expect } from 'vitest';
import { itemRotationDeg } from '../InternalOrderDetail';
import type { OrderItem } from '@/types/internal';

const item = (over: Partial<OrderItem>): OrderItem => ({ id: 'i1', quantity: 1, unitPrice: 1, totalPrice: 1, ...over });

describe('itemRotationDeg (#369)', () => {
  it("returns the customer's orientation so staff see the part as it was priced", () => {
    expect(itemRotationDeg(item({ rotationXDeg: 90, rotationYDeg: 0, rotationZDeg: 45 }))).toEqual([90, 0, 45]);
  });

  it('is undefined for the as-uploaded pose, so the viewer shows the file as is', () => {
    expect(itemRotationDeg(item({}))).toBeUndefined();
    expect(itemRotationDeg(item({ rotationXDeg: 0, rotationYDeg: null, rotationZDeg: undefined }))).toBeUndefined();
  });
});
