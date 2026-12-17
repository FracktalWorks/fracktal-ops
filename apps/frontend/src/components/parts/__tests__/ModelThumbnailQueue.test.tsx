import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';

// jsdom has no WebGL: a stand-in renderer whose context can be lost.
const renderers: Array<{ lost: boolean }> = [];
vi.mock('three', async (importOriginal) => {
  const actual = await importOriginal<typeof import('three')>();
  class FakeRenderer {
    state = { lost: false };
    domElement = { toDataURL: () => `data:image/png;base64,r${renderers.length}` };
    constructor() { renderers.push(this.state); }
    getContext() { return { isContextLost: () => this.state.lost }; }
    setSize() {}
    setClearColor() {}
    render() {}
    dispose() {}
  }
  return { ...actual, WebGLRenderer: FakeRenderer };
});

import { ModelThumbnail } from '../ModelThumbnail';

// One-triangle binary STL.
function stl(): ArrayBuffer {
  const buf = new ArrayBuffer(84 + 50);
  const view = new DataView(buf);
  view.setUint32(80, 1, true);
  [0, 0, 0, 1, 0, 0, 0, 1, 0].forEach((v, i) => view.setFloat32(84 + 12 + i * 4, v, true));
  return buf;
}

beforeEach(() => {
  renderers.length = 0;
});

describe('part thumbnails (2026-10-26)', () => {
  it('uses the fallback thumbnail without logging when the model URL is missing', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    let resolveFetch: (response: { ok: false; status: number }) => void = () => {};
    const fetchSpy = vi.fn(() => new Promise<{ ok: false; status: number }>((resolve) => {
      resolveFetch = resolve;
    }));
    vi.stubGlobal('fetch', fetchSpy);
    const { container } = render(<ModelThumbnail modelUrl="https://x/api/files/quote/missing.stl" />);

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledOnce());
    resolveFetch({ ok: false, status: 404 });
    await waitFor(() => expect(container.querySelector('.animate-spin')).toBeNull());
    expect(screen.queryByAltText('Model preview')).not.toBeInTheDocument();
    expect(container.querySelector('svg')).toBeInTheDocument();
    expect(consoleError).not.toHaveBeenCalled();

    consoleError.mockRestore();
    vi.unstubAllGlobals();
  });

  it('starts every download at once, not one after another', async () => {
    const fetchSpy = vi.fn(() => new Promise(() => {})); // downloads that never finish
    vi.stubGlobal('fetch', fetchSpy);
    render(
      <>
        <ModelThumbnail modelUrl="https://x/api/files/quote/big-1.stl" />
        <ModelThumbnail modelUrl="https://x/api/files/quote/big-2.stl" />
        <ModelThumbnail modelUrl="https://x/api/files/quote/big-3.stl" />
      </>,
    );
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(3));
    vi.unstubAllGlobals();
  });

  it('gets a new renderer after the browser takes the WebGL context away', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, arrayBuffer: async () => stl() })));
    const { unmount } = render(<ModelThumbnail modelUrl="https://x/api/files/quote/a.stl" />);
    await waitFor(() => expect(screen.getByAltText('Model preview')).toBeInTheDocument());
    unmount();

    renderers[0].lost = true; // e.g. GPU memory pressure from large parts
    render(<ModelThumbnail modelUrl="https://x/api/files/quote/b.stl" />);
    await waitFor(() => expect(screen.getByAltText('Model preview')).toBeInTheDocument());
    expect(renderers).toHaveLength(2);
    vi.unstubAllGlobals();
  });
});
