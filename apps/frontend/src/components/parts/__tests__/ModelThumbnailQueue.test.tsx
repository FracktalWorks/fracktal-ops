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

  it('degrades gracefully on HTTP 404 without console.error and does not refetch the same missing URL (#625)', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const fetchSpy = vi.fn(async () => ({ ok: false, status: 404 }));
    vi.stubGlobal('fetch', fetchSpy);

    const { unmount } = render(<ModelThumbnail modelUrl="https://x/api/files/quote/missing-404.stl" />);
    await waitFor(() => expect(fetchSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(document.querySelector('.animate-spin')).toBeNull());

    expect(screen.queryByAltText('Model preview')).not.toBeInTheDocument();
    expect(errorSpy).not.toHaveBeenCalled();

    // Remounting with the same permanently missing URL should not trigger a duplicate fetch.
    unmount();
    render(<ModelThumbnail modelUrl="https://x/api/files/quote/missing-404.stl" />);
    await waitFor(() => expect(document.querySelector('.animate-spin')).toBeNull());
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    errorSpy.mockRestore();
    vi.unstubAllGlobals();
  });

  it('handles transient 500 failure with console.warn and preserves an existing rendered thumbnail (#625)', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const fetchSpy = vi.fn()
      .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => stl() })
      .mockResolvedValueOnce({ ok: false, status: 500 });
    vi.stubGlobal('fetch', fetchSpy);

    const { rerender } = render(<ModelThumbnail modelUrl="https://x/api/files/quote/good-first.stl" />);
    await waitFor(() => expect(screen.getByAltText('Model preview')).toBeInTheDocument());

    // Subsequent transient 500 failure on URL swap keeps the already-rendered preview and clears spinner
    rerender(<ModelThumbnail modelUrl="https://x/api/files/quote/transient-500.stl" />);
    await waitFor(() => expect(warnSpy).toHaveBeenCalledTimes(1));
    expect(screen.getByAltText('Model preview')).toBeInTheDocument();
    expect(document.querySelector('.animate-spin')).toBeNull();
    expect(errorSpy).not.toHaveBeenCalled();

    errorSpy.mockRestore();
    warnSpy.mockRestore();
    vi.unstubAllGlobals();
  });

  it('clears previous thumbnail when switching to a terminal 404 URL (both fresh and remembered) (#625)', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const fetchSpy = vi.fn()
      .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => stl() })
      .mockResolvedValueOnce({ ok: false, status: 404 })
      .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => stl() });
    vi.stubGlobal('fetch', fetchSpy);

    const { rerender } = render(<ModelThumbnail modelUrl="https://x/api/files/quote/good-swap-1.stl" />);
    await waitFor(() => expect(screen.getByAltText('Model preview')).toBeInTheDocument());

    // Switching to a 404 URL clears the previous model's preview
    rerender(<ModelThumbnail modelUrl="https://x/api/files/quote/terminal-swap-404.stl" />);
    await waitFor(() => expect(screen.queryByAltText('Model preview')).not.toBeInTheDocument());
    expect(document.querySelector('.animate-spin')).toBeNull();

    // Switching back to a valid URL then to the remembered 404 URL also clears the preview without refetching
    rerender(<ModelThumbnail modelUrl="https://x/api/files/quote/good-swap-2.stl" />);
    await waitFor(() => expect(screen.getByAltText('Model preview')).toBeInTheDocument());
    rerender(<ModelThumbnail modelUrl="https://x/api/files/quote/terminal-swap-404.stl" />);
    await waitFor(() => expect(screen.queryByAltText('Model preview')).not.toBeInTheDocument());
    expect(fetchSpy).toHaveBeenCalledTimes(3);
    expect(errorSpy).not.toHaveBeenCalled();

    errorSpy.mockRestore();
    vi.unstubAllGlobals();
  });
});

// Retention (Metorite 1576): "File deleted" only when the backend says the
// retention job deleted the file (detail.code). Any other 404 -- possibly a
// real data loss -- keeps the plain fallback.
describe('a part whose file is gone', () => {
  const reason = 'This file was deleted under our retention policy: model files are kept 35 days after the last quote or a cancellation, and 21 days after delivery. Upload the file again to quote or order it.';

  function stub404(detail: unknown) {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => ({ detail }) })));
  }

  it('shows "File deleted" with the reason when the 404 is marked deleted_by_retention', async () => {
    stub404({ code: 'deleted_by_retention', message: reason });
    const { unmount } = render(<ModelThumbnail modelUrl="https://x/api/files/quote/retired-1.stl" />);
    await waitFor(() => expect(screen.getByText('File deleted')).toBeInTheDocument());
    expect(screen.getByRole('button')).toHaveAttribute('title', reason);

    // Remembered with the terminal failure: a remount shows it without refetching.
    unmount();
    render(<ModelThumbnail modelUrl="https://x/api/files/quote/retired-1.stl" />);
    expect(screen.getByText('File deleted')).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it('keeps the plain fallback for a 404 without the marker', async () => {
    stub404('File not found in storage.');
    render(<ModelThumbnail modelUrl="https://x/api/files/quote/lost-1.stl" />);
    await waitFor(() => expect(document.querySelector('.animate-spin')).toBeNull());
    expect(screen.queryByText('File deleted')).not.toBeInTheDocument();
    expect(screen.getByRole('button')).not.toHaveAttribute('title');
    vi.unstubAllGlobals();
  });
});
