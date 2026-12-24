import { describe, it, expect, beforeEach, vi } from 'vitest';
import axios from 'axios';
import { useProjectStore, type SavedProject } from '../projectStore';

// The backend serves GET/PATCH/DELETE /projects/{id} to a guest only with
// the access token it issued at creation (projects.py,
// _assert_project_access). Losing that token anywhere in the store means
// the next save 404s and the project is silently re-created.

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
const mocked = axios as unknown as {
  get: ReturnType<typeof vi.fn>; post: ReturnType<typeof vi.fn>; patch: ReturnType<typeof vi.fn>;
};

const base: SavedProject = {
  id: 'local-1',
  name: 'Project Kestrel',
  status: 'configuring',
  items: [],
  savedAt: '2026-09-30T00:00:00.000Z',
};

describe('projectStore access token', () => {
  beforeEach(() => {
    mocked.get.mockReset();
    mocked.post.mockReset();
    mocked.patch.mockReset();
    useProjectStore.setState({ projects: [], activeSessionProjectId: null });
  });

  it('keeps the token from create and sends it on the next patch', async () => {
    useProjectStore.setState({ projects: [{ ...base }] });
    mocked.post.mockResolvedValue({ data: { project: { id: 'backend-1' }, accessToken: 'tok-1' } });
    mocked.patch.mockResolvedValue({ data: {} });

    await useProjectStore.getState().syncToBackend('local-1');
    const saved = useProjectStore.getState().projects[0];
    expect(saved.backendId).toBe('backend-1');
    expect(saved.accessToken).toBe('tok-1');

    await useProjectStore.getState().patchBackend('local-1', { status: 'needs_help' });
    const [url, , config] = mocked.patch.mock.calls[mocked.patch.mock.calls.length - 1]!;
    expect(url).toMatch(/\/projects\/backend-1$/);
    expect((config as any).headers['X-Project-Token']).toBe('tok-1');
  });

  it('does not drop the token when the project is re-fetched', async () => {
    useProjectStore.setState({ projects: [{ ...base, backendId: 'backend-1', accessToken: 'tok-1' }] });
    mocked.get.mockResolvedValue({ data: { project: { id: 'backend-1', name: 'Project Kestrel', status: 'configuring', items: [] } } });

    await useProjectStore.getState().fetchProjectFromBackend('local-1');
    const [, config] = mocked.get.mock.calls[mocked.get.mock.calls.length - 1]!;
    expect((config as any).headers['X-Project-Token']).toBe('tok-1');
    expect(useProjectStore.getState().projects[0].accessToken).toBe('tok-1');
  });

  it('stores the token handed over by a resume link', async () => {
    mocked.get.mockResolvedValue({ data: { project: { id: 'backend-9', name: 'Resumed', status: 'configuring', items: [] } } });

    await useProjectStore.getState().fetchProjectFromBackend('backend-9', 'tok-resume');
    const [, config] = mocked.get.mock.calls[mocked.get.mock.calls.length - 1]!;
    expect((config as any).headers['X-Project-Token']).toBe('tok-resume');
    expect(useProjectStore.getState().projects[0].accessToken).toBe('tok-resume');
  });

  it('forgets a refused token and re-creates the project to get a new one', async () => {
    useProjectStore.setState({ projects: [{ ...base, backendId: 'old', accessToken: 'stale' }] });
    // Refused once (stale token); the re-created project's patch succeeds.
    mocked.patch.mockRejectedValueOnce({ response: { status: 404 } }).mockResolvedValue({ data: {} });
    mocked.post.mockResolvedValue({ data: { project: { id: 'backend-2' }, accessToken: 'tok-2' } });

    await useProjectStore.getState().patchBackend('local-1', { status: 'needs_help' });
    await vi.waitFor(() => expect(useProjectStore.getState().projects[0].accessToken).toBe('tok-2'));
    expect(useProjectStore.getState().projects[0].backendId).toBe('backend-2');
  });
});

describe('projectStore re-create loop (2026-10-05: 5,332 duplicate projects)', () => {
  beforeEach(() => {
    mocked.get.mockReset();
    mocked.post.mockReset();
    mocked.patch.mockReset();
  });

  it('a project whose every save is refused is re-created once, not forever', async () => {
    useProjectStore.setState({ projects: [{ ...base, id: 'loop-1', backendId: 'old', accessToken: 'stale' }], activeSessionProjectId: null });
    // The 2026-10-05 conditions: the server refuses every PATCH with 404.
    mocked.patch.mockRejectedValue({ response: { status: 404 } });
    let created = 0;
    mocked.post.mockImplementation(async () => ({ data: { project: { id: `backend-${++created}` }, accessToken: `tok-${created}` } }));

    await useProjectStore.getState().patchBackend('loop-1', { status: 'needs_help' });
    // Give any runaway loop time to spin.
    await new Promise((r) => setTimeout(r, 300));
    expect(created).toBe(1);
  });
});

describe('projectStore create is not an upsert (manual-review continue)', () => {
  beforeEach(() => {
    mocked.post.mockReset();
    // The block above leaves PATCH refusing with 404; saves here succeed.
    mocked.patch.mockReset().mockResolvedValue({ data: {} });
    useProjectStore.setState({ projects: [], activeSessionProjectId: null });
  });

  it('does not POST a project that already has a backendId', async () => {
    useProjectStore.setState({ projects: [{ ...base, backendId: 'backend-1', accessToken: 'tok-1' }] });
    mocked.post.mockResolvedValue({ data: { project: { id: 'backend-2' }, accessToken: 'tok-2' } });

    await useProjectStore.getState().syncToBackend('local-1');
    expect(mocked.post).not.toHaveBeenCalled();
    expect(useProjectStore.getState().projects[0].backendId).toBe('backend-1');
    expect(useProjectStore.getState().projects[0].accessToken).toBe('tok-1');
  });

  it('still POSTs a project without a backendId, once', async () => {
    useProjectStore.setState({ projects: [{ ...base }] });
    mocked.post.mockResolvedValue({ data: { project: { id: 'backend-1' }, accessToken: 'tok-1' } });

    await useProjectStore.getState().syncToBackend('local-1');
    await useProjectStore.getState().syncToBackend('local-1');
    const creates = mocked.post.mock.calls.filter(([url]) => /\/projects\/$/.test(String(url)));
    expect(creates).toHaveLength(1);
    expect(useProjectStore.getState().projects[0].backendId).toBe('backend-1');
  });

  it('sends the item fileId, quoteLineId and fileName with a help request', async () => {
    useProjectStore.setState({
      projects: [{
        ...base,
        backendId: 'backend-1',
        accessToken: 'tok-1',
        items: [{ id: 'client-item-1', fileId: 'file-1', quoteLineId: 'ql-1', fileName: 'bracket.stl', quantity: 1 }],
      }],
    });
    mocked.post.mockResolvedValue({ data: { project: { id: 'backend-1' } } });

    await useProjectStore.getState().requestItemHelp('local-1', 'client-item-1');
    const [url, body] = mocked.post.mock.calls.at(-1)!;
    expect(url).toMatch(/\/projects\/backend-1\/request-help$/);
    expect(body).toMatchObject({
      itemId: 'client-item-1',
      fileId: 'file-1',
      quoteLineId: 'ql-1',
      fileName: 'bracket.stl',
    });
  });
});

describe('projectStore DFM fields (#326)', () => {
  beforeEach(() => {
    mocked.post.mockReset();
    useProjectStore.setState({ projects: [], activeSessionProjectId: null });
  });

  it('sends staff the material-aware score when there is no drop-time DFM report', async () => {
    // Parts no longer get a drop-time DFM report; the Calculate-time score
    // (0-100) is what staff lead routing must see.
    useProjectStore.setState({
      projects: [{ ...base, items: [{ fileName: 'a.stl', quantity: 1, dfmScore: 25 }] }],
    });
    mocked.post.mockResolvedValue({ data: { project: { id: 'backend-1' }, accessToken: 'tok' } });

    await useProjectStore.getState().syncToBackend('local-1');
    const [, body] = mocked.post.mock.calls.at(-1)!;
    expect((body as any).items[0]).toMatchObject({ dfmScore: 25, dfmVerdict: 'fail' });
  });
});
