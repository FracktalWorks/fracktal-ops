import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { JobCard } from '../JobCard';
import type { JobItem } from '@/types/customer';
import { useCustomerJobStore } from '@/store/customerJobStore';

const mockJobItem: JobItem = {
  id: 'job-item-1',
  file: {
    id: 'file-1',
    name: 'housing.stl',
    size: 2048,
    type: 'model/stl',
    url: 'blob:fake-url',
    uploadedAt: new Date(),
    geometryHash: 'hash456',
    volumeMm3: 25000,
    surfaceAreaMm2: 6000,
    boundingBox: [50, 40, 30],
    triangleCount: 1200,
    isManifold: true,
    analysisStatus: 'ready',
  },
  config: {
    materialId: '1',
    color: 'Black',
    infillPercent: 30,
    infillOptionId: null,
    precisionId: '2',
    precisionOptionId: null,
    quantity: 2,
    applicationCategoryId: null,
    subApplicationId: null,
    selectedProcessKey: null,
  },
  viewer: {
    units: 'mm',
    lastOrientation: 'FRONT',
    isWireframe: false,
  },
  revision: 1,
  existsInLibrary: false,
  addedAt: new Date(),
};

describe('JobCard Component', () => {
  const onConfigureMock = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    useCustomerJobStore.setState({
      currentJob: {
        id: 'job-1',
        status: 'configuring',
        items: [mockJobItem],
        createdAt: new Date(),
        updatedAt: new Date(),
      },
    });
  });

  it('renders compact mode with file name, quantity, and total price', () => {
    const pricedItem: JobItem = {
      ...mockJobItem,
      pricing: {
        unitPrice: 150,
        totalPrice: 300,
        breakdown: { materialCost: 100, printingCost: 150, finishingCost: 50 },
        estimatedDays: 4,
      },
    };

    render(
      <JobCard
        item={pricedItem}
        onConfigure={onConfigureMock}
        compact={true}
      />
    );

    expect(screen.getByText('housing.stl')).toBeInTheDocument();
    expect(screen.getByText('Qty: 2')).toBeInTheDocument();
    expect(screen.getByText('₹300.00')).toBeInTheDocument();
  });

  it('renders standard mode pending pricing status', () => {
    render(
      <JobCard
        item={mockJobItem}
        onConfigure={onConfigureMock}
      />
    );

    expect(screen.getByText('housing.stl')).toBeInTheDocument();
    expect(screen.getByText('25.0 cm³ • 50 × 40 × 30 mm')).toBeInTheDocument();
    expect(screen.getByText('Pending')).toBeInTheDocument();
    expect(screen.getByText('Calculating...')).toBeInTheDocument();
  });

  it('renders standard mode priced state with details', () => {
    const pricedItem: JobItem = {
      ...mockJobItem,
      pricing: {
        unitPrice: 200,
        totalPrice: 400,
        breakdown: { materialCost: 150, printingCost: 200, finishingCost: 50 },
        estimatedDays: 3,
      },
    };

    render(
      <JobCard
        item={pricedItem}
        onConfigure={onConfigureMock}
      />
    );

    expect(screen.getByText('Priced')).toBeInTheDocument();
    expect(screen.getByText('₹200.00/unit')).toBeInTheDocument();
    expect(screen.getByText('₹400.00')).toBeInTheDocument();
    expect(screen.getByText('3 days')).toBeInTheDocument();
  });

  it('triggers onConfigure callback when configure button is clicked', () => {
    render(
      <JobCard
        item={mockJobItem}
        onConfigure={onConfigureMock}
      />
    );

    const configureBtn = screen.getByRole('button', { name: /configure/i });
    fireEvent.click(configureBtn);

    expect(onConfigureMock).toHaveBeenCalledWith('job-item-1');
  });

  it('removes file from job when delete button is clicked', () => {
    const removeFileSpy = vi.spyOn(useCustomerJobStore.getState(), 'removeFileFromJob');

    render(
      <JobCard
        item={mockJobItem}
        onConfigure={onConfigureMock}
      />
    );

    const buttons = screen.getAllByRole('button');
    const deleteBtn = buttons[1]; // Second button is the delete button
    fireEvent.click(deleteBtn);

    expect(removeFileSpy).toHaveBeenCalledWith('job-item-1');
  });
});
