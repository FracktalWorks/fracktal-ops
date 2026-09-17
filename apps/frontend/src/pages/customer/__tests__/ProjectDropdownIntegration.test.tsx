import React, { useState, useMemo } from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { useProjectStore, type SavedProject } from '@/store/projectStore';
import { buildProjectDropdownOptions } from '@/lib/projectDropdownUtils';

function createTestProject(id: string, name: string, status: SavedProject['status'] = 'configuring'): SavedProject {
  return {
    id,
    name,
    status,
    savedAt: new Date().toISOString(),
    items: [
      {
        id: `item-${id}`,
        fileName: `${name.toLowerCase().replace(/\s+/g, '_')}.stl`,
        quantity: 1,
      },
    ],
  };
}

/**
 * Dropdown selector reflecting the exact upload project selection in CustomerHomePage
 */
function ProjectUploadSelectHarness({ onOrder }: { onOrder?: (projId: string) => Promise<boolean> }) {
  const { projects, markProjectOrdered } = useProjectStore();
  const [selectedPromptOption, setSelectedPromptOption] = useState<'existing' | 'new'>('existing');
  const [targetProjectId, setTargetProjectId] = useState<string>('');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const projectOptions = useMemo(() => buildProjectDropdownOptions(projects), [projects]);

  React.useEffect(() => {
    if (projectOptions.length === 0) {
      setSelectedPromptOption('new');
      setTargetProjectId('');
    } else if (!projectOptions.some((opt) => opt.id === targetProjectId)) {
      setTargetProjectId(projectOptions[0]?.id || '');
    }
  }, [projectOptions, targetProjectId]);

  const handleOrderPlacement = async (idToOrder: string) => {
    setErrorMessage(null);
    try {
      if (onOrder) {
        const success = await onOrder(idToOrder);
        if (!success) {
          throw new Error('Server returned HTTP 500');
        }
      }
      // On success, mark project ordered
      markProjectOrdered(idToOrder);
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : 'Order Failed');
    }
  };

  return (
    <div>
      <div data-testid="selected-option-type">{selectedPromptOption}</div>
      {errorMessage && <div role="alert">{errorMessage}</div>}

      <button
        type="button"
        data-testid="btn-existing"
        disabled={projectOptions.length === 0}
        onClick={() => setSelectedPromptOption('existing')}
      >
        Existing Project
      </button>

      <button
        type="button"
        data-testid="btn-new"
        onClick={() => setSelectedPromptOption('new')}
      >
        New Project
      </button>

      <select
        aria-label="Select Project"
        data-testid="project-dropdown"
        value={targetProjectId}
        onChange={(e) => setTargetProjectId(e.target.value)}
      >
        {projectOptions.length === 0 ? (
          <option value="" disabled>
            No available projects
          </option>
        ) : (
          projectOptions.map((opt) => (
            <option key={opt.id} value={opt.id} data-testid={`option-${opt.id}`}>
              {opt.displayText}
            </option>
          ))
        )}
      </select>

      {/* Helper trigger buttons for simulation */}
      <div data-testid="actions">
        {projects.map((p) => (
          <button
            key={p.id}
            data-testid={`order-btn-${p.id}`}
            onClick={() => handleOrderPlacement(p.id)}
          >
            Order {p.name}
          </button>
        ))}
      </div>
    </div>
  );
}

describe('ProjectDropdownIntegration - Issue #165 Component & Integration Flows', () => {
  beforeEach(() => {
    useProjectStore.setState({
      projects: [],
      activeSessionProjectId: null,
    });
  });

  it('starts with 3 projects, orders first, verifies first removed and remaining become Project 1 and Project 2', async () => {
    const p1 = createTestProject('proj-uuid-1', 'Project 1');
    const p2 = createTestProject('proj-uuid-2', 'Project 2');
    const p3 = createTestProject('proj-uuid-3', 'Project 3');

    useProjectStore.setState({ projects: [p1, p2, p3] });

    render(<ProjectUploadSelectHarness />);

    const select = screen.getByTestId('project-dropdown') as HTMLSelectElement;
    const options = Array.from(select.querySelectorAll('option'));

    expect(options).toHaveLength(3);
    expect(options[0].value).toBe('proj-uuid-1');
    expect(options[0].textContent).toBe('Project 1 (1 part)');
    expect(options[1].value).toBe('proj-uuid-2');
    expect(options[1].textContent).toBe('Project 2 (1 part)');
    expect(options[2].value).toBe('proj-uuid-3');
    expect(options[2].textContent).toBe('Project 3 (1 part)');

    // Order the first project (Project 1)
    const orderBtn1 = screen.getByTestId('order-btn-proj-uuid-1');
    await act(async () => {
      fireEvent.click(orderBtn1);
    });

    // Verify Project 1 is removed and remaining projects are re-sequenced sequentially
    const updatedOptions = Array.from(select.querySelectorAll('option'));
    expect(updatedOptions).toHaveLength(2);

    // Old Project 2 (proj-uuid-2) -> new Project 1
    expect(updatedOptions[0].value).toBe('proj-uuid-2');
    expect(updatedOptions[0].textContent).toBe('Project 1 (1 part)');

    // Old Project 3 (proj-uuid-3) -> new Project 2
    expect(updatedOptions[1].value).toBe('proj-uuid-3');
    expect(updatedOptions[1].textContent).toBe('Project 2 (1 part)');
  });

  it('orders middle item and verifies correct reindexing with zero gaps', async () => {
    const p1 = createTestProject('proj-uuid-1', 'Project 1');
    const p2 = createTestProject('proj-uuid-2', 'Project 2');
    const p3 = createTestProject('proj-uuid-3', 'Project 3');

    useProjectStore.setState({ projects: [p1, p2, p3] });

    render(<ProjectUploadSelectHarness />);

    const select = screen.getByTestId('project-dropdown') as HTMLSelectElement;

    // Order the middle project (Project 2)
    const orderBtn2 = screen.getByTestId('order-btn-proj-uuid-2');
    await act(async () => {
      fireEvent.click(orderBtn2);
    });

    const updatedOptions = Array.from(select.querySelectorAll('option'));
    expect(updatedOptions).toHaveLength(2);

    // Project 1 (proj-uuid-1) stays Project 1
    expect(updatedOptions[0].value).toBe('proj-uuid-1');
    expect(updatedOptions[0].textContent).toBe('Project 1 (1 part)');

    // Old Project 3 (proj-uuid-3) becomes new Project 2 (zero gaps!)
    expect(updatedOptions[1].value).toBe('proj-uuid-3');
    expect(updatedOptions[1].textContent).toBe('Project 2 (1 part)');
  });

  it('on order API failure, does not remove or relabel; keeps prior state and shows error', async () => {
    const p1 = createTestProject('proj-uuid-1', 'Project 1');
    const p2 = createTestProject('proj-uuid-2', 'Project 2');
    const p3 = createTestProject('proj-uuid-3', 'Project 3');

    useProjectStore.setState({ projects: [p1, p2, p3] });

    const mockFailedApi = vi.fn().mockResolvedValue(false);

    render(<ProjectUploadSelectHarness onOrder={mockFailedApi} />);

    const select = screen.getByTestId('project-dropdown') as HTMLSelectElement;

    // Attempt to order first project, which fails API call
    const orderBtn1 = screen.getByTestId('order-btn-proj-uuid-1');
    await act(async () => {
      fireEvent.click(orderBtn1);
    });

    expect(mockFailedApi).toHaveBeenCalledWith('proj-uuid-1');

    // Verify error rendered
    expect(screen.getByRole('alert')).toHaveTextContent('Server returned HTTP 500');

    // Verify state was NOT modified
    const optionsAfterFail = Array.from(select.querySelectorAll('option'));
    expect(optionsAfterFail).toHaveLength(3);
    expect(optionsAfterFail[0].value).toBe('proj-uuid-1');
    expect(optionsAfterFail[0].textContent).toBe('Project 1 (1 part)');
    expect(optionsAfterFail[1].value).toBe('proj-uuid-2');
    expect(optionsAfterFail[1].textContent).toBe('Project 2 (1 part)');
    expect(optionsAfterFail[2].value).toBe('proj-uuid-3');
    expect(optionsAfterFail[2].textContent).toBe('Project 3 (1 part)');
  });

  it('handles empty state when all projects are ordered', async () => {
    const p1 = createTestProject('proj-uuid-1', 'Project 1');
    useProjectStore.setState({ projects: [p1] });

    render(<ProjectUploadSelectHarness />);

    const select = screen.getByTestId('project-dropdown') as HTMLSelectElement;
    expect(select.querySelectorAll('option')).toHaveLength(1);
    expect(screen.getByTestId('btn-existing')).not.toBeDisabled();

    // Order the only project
    const orderBtn1 = screen.getByTestId('order-btn-proj-uuid-1');
    await act(async () => {
      fireEvent.click(orderBtn1);
    });

    // Verify dropdown shows disabled placeholder option
    const emptyOptions = Array.from(select.querySelectorAll('option'));
    expect(emptyOptions).toHaveLength(1);
    expect(emptyOptions[0].value).toBe('');
    expect(emptyOptions[0].disabled).toBe(true);
    expect(emptyOptions[0].textContent).toBe('No available projects');

    // Existing project button is disabled
    expect(screen.getByTestId('btn-existing')).toBeDisabled();

    // Selection automatically switched to 'new'
    expect(screen.getByTestId('selected-option-type')).toHaveTextContent('new');
  });

  it('uses stable IDs for identity across multiple sequential orderings', async () => {
    const p1 = createTestProject('uuid-alpha', 'Project 1');
    const p2 = createTestProject('uuid-beta', 'Project 2');
    const p3 = createTestProject('uuid-gamma', 'Project 3');

    useProjectStore.setState({ projects: [p1, p2, p3] });

    render(<ProjectUploadSelectHarness />);
    const select = screen.getByTestId('project-dropdown') as HTMLSelectElement;

    // Order first (alpha)
    await act(async () => {
      fireEvent.click(screen.getByTestId('order-btn-uuid-alpha'));
    });

    let opts = Array.from(select.querySelectorAll('option'));
    expect(opts.map((o) => ({ id: o.value, text: o.textContent }))).toEqual([
      { id: 'uuid-beta', text: 'Project 1 (1 part)' },
      { id: 'uuid-gamma', text: 'Project 2 (1 part)' },
    ]);

    // Order new first (beta)
    await act(async () => {
      fireEvent.click(screen.getByTestId('order-btn-uuid-beta'));
    });

    opts = Array.from(select.querySelectorAll('option'));
    expect(opts.map((o) => ({ id: o.value, text: o.textContent }))).toEqual([
      { id: 'uuid-gamma', text: 'Project 1 (1 part)' },
    ]);

    // Order final (gamma)
    await act(async () => {
      fireEvent.click(screen.getByTestId('order-btn-uuid-gamma'));
    });

    opts = Array.from(select.querySelectorAll('option'));
    expect(opts).toHaveLength(1);
    expect(opts[0].textContent).toBe('No available projects');
  });
});
