import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import axios from 'axios';
import { ResumeSessionPage } from '@/pages/customer/ResumeSessionPage';
import { useProjectStore } from '@/store/projectStore';

// A resume link carries the BACKEND project id. When this browser already
// holds the project, the store keeps its LOCAL id, so the session must point
// at the local id; otherwise the home page finds no project with the session
// id and creates a duplicate one.

vi.mock('axios', () => {
  // lib/api.ts builds clients with axios.create() and registers interceptors
  // at import time; those just need to exist here.
  const client = () => ({
    get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn(),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
  });
  const root = { ...client(), create: vi.fn(client), isAxiosError: vi.fn(() => false) };
  return { default: root };
});
const mocked = axios as unknown as { get: ReturnType<typeof vi.fn> };

const resumeSession = vi.fn();
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  resumeSession: (...a: unknown[]) => resumeSession(...a),
}));

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => ({
  ...(await vi.importActual<object>('react-router-dom')),
  useNavigate: () => mockNavigate,
}));
vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));

describe('ResumeSessionPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({ projects: [], activeSessionProjectId: null });
  });

  it('points the session at the local id of a project this browser already holds', async () => {
    useProjectStore.setState({
      projects: [{
        id: 'local-1',
        backendId: 'b-1',
        name: 'Project 1',
        status: 'configuring',
        items: [],
        savedAt: '2026-12-01T00:00:00.000Z',
      }],
    });
    resumeSession.mockResolvedValue({ project: { id: 'b-1' }, accessToken: 'tok-resume' });
    mocked.get.mockResolvedValue({ data: { project: { id: 'b-1', name: 'Project 1', status: 'configuring', items: [] } } });

    render(
      <MemoryRouter initialEntries={['/resume?token=abc']}>
        <ResumeSessionPage />
      </MemoryRouter>,
    );

    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/', { replace: true }));
    const { projects, activeSessionProjectId } = useProjectStore.getState();
    expect(activeSessionProjectId).toBe('local-1');
    expect(projects).toHaveLength(1);
    expect(projects[0]).toMatchObject({ id: 'local-1', backendId: 'b-1' });
  });

  it('uses the backend id for a project this browser has not seen', async () => {
    resumeSession.mockResolvedValue({ project: { id: 'b-9' }, accessToken: 'tok-resume' });
    mocked.get.mockResolvedValue({ data: { project: { id: 'b-9', name: 'Resumed', status: 'configuring', items: [] } } });

    render(
      <MemoryRouter initialEntries={['/resume?token=abc']}>
        <ResumeSessionPage />
      </MemoryRouter>,
    );

    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/', { replace: true }));
    const { projects, activeSessionProjectId } = useProjectStore.getState();
    expect(activeSessionProjectId).toBe('b-9');
    expect(projects.some((p) => p.id === activeSessionProjectId)).toBe(true);
  });
});
