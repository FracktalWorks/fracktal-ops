import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ProjectsPage from '../customer/ProjectsPage';
import { useProjectStore, type SavedProject } from '@/store/projectStore';

const project = (id: string, status: SavedProject['status'], fileName: string): SavedProject => ({
  id, name: 'Project 1', status, savedAt: '2026-10-13T06:00:00Z', createdAt: '2026-10-13T06:00:00Z',
  items: [{ id: `${id}-i`, fileName, quantity: 1 } as any],
});

describe('My projects after an order', () => {
  beforeEach(() => {
    useProjectStore.setState({
      projects: [project('a', 'ordered', 'gear.stl'), project('b', 'needs_help', 'croc.stl'), project('c', 'configuring', 'clip.stl')],
      activeSessionProjectId: null,
    } as any);
  });

  it('a fully ordered project is not listed; it is under My Orders', () => {
    render(<MemoryRouter><ProjectsPage /></MemoryRouter>);
    expect(screen.queryByText(/^gear · /)).not.toBeInTheDocument();
    expect(screen.getByText(/^croc · /)).toBeInTheDocument(); // still with our engineers
    expect(screen.getByText(/^clip · /)).toBeInTheDocument();
    expect(screen.getByText(/1 ordered project is in/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'My orders' })).toBeInTheDocument();
  });

  it('never shows an empty or numbered project name', () => {
    render(<MemoryRouter><ProjectsPage /></MemoryRouter>);
    expect(screen.queryByText(/^Project \d+$/)).not.toBeInTheDocument();
  });
});
