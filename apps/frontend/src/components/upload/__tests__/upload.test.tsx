import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { UploadProgressBar } from '../UploadProgressBar';
import { LargeFilePreview } from '../LargeFilePreview';

describe('UploadProgressBar', () => {
  it('shows the percentage and updates with it', () => {
    const { rerender } = render(<UploadProgressBar percent={12} loaded={36e6} total={300e6} />);
    expect(screen.getByText('12%')).toBeInTheDocument();
    expect(screen.getByText('36 MB / 300 MB')).toBeInTheDocument();
    rerender(<UploadProgressBar percent={87.6} loaded={262e6} total={300e6} />);
    expect(screen.getByText('88%')).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '88');
  });

  it('Cancel calls back', () => {
    const onCancel = vi.fn();
    render(<UploadProgressBar percent={50} onCancel={onCancel} />);
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

describe('LargeFilePreview', () => {
  it('names the file, its size and box, and says there is no preview', () => {
    render(<LargeFilePreview fileName="housing.stl" sizeBytes={212_400_000} boundingBox={[410.2, 300, 95.5]} />);
    expect(screen.getByText('housing.stl')).toBeInTheDocument();
    expect(screen.getByText(/212 MB/)).toBeInTheDocument();
    expect(screen.getByText(/410\.2 × 300\.0 × 95\.5 mm/)).toBeInTheDocument();
    expect(screen.getByText('Large file: preview not shown')).toBeInTheDocument();
  });

  it('leaves out an unknown box', () => {
    render(<LargeFilePreview fileName="a.stl" sizeBytes={60e6} boundingBox={[0, 0, 0]} />);
    expect(screen.queryByText(/mm$/)).not.toBeInTheDocument();
  });
});
