import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DataTable, type DataTableColumn } from '../DataTable';

interface Row {
  id: string;
  name: string;
  material: string;
}

const columns: DataTableColumn<Row>[] = [
  { key: 'name', header: 'Name', render: (r) => r.name },
  { key: 'material', header: 'Material', render: (r) => r.material },
];

const rows: Row[] = [
  { id: '1', name: 'Bracket', material: 'ABS (ABS)' },
  { id: '2', name: 'Housing', material: 'PLA' },
];

describe('DataTable search and clear behavior (#619)', () => {
  it('filters case-insensitively and restores all rows when cleared', async () => {
    const user = userEvent.setup();
    render(
      <DataTable
        columns={columns}
        data={rows}
        getRowKey={(r) => r.id}
        searchPlaceholder="Search rows..."
        searchKeys={(r) => [r.name, r.material]}
      />
    );

    const input = screen.getByPlaceholderText('Search rows...');
    await user.type(input, 'abs');
    expect(screen.getByText('Bracket')).toBeInTheDocument();
    expect(screen.queryByText('Housing')).not.toBeInTheDocument();

    await user.clear(input);
    expect(screen.getByText('Bracket')).toBeInTheDocument();
    expect(screen.getByText('Housing')).toBeInTheDocument();
    expect(screen.queryByText('No results match your search')).not.toBeInTheDocument();
  });

  it('treats whitespace-only input as empty search for both non-empty and empty data', async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <DataTable
        columns={columns}
        data={rows}
        getRowKey={(r) => r.id}
        emptyMessage="No orders yet"
        searchPlaceholder="Search rows..."
        searchKeys={(r) => [r.name, r.material]}
      />
    );

    const input = screen.getByPlaceholderText('Search rows...');
    await user.type(input, '   ');
    expect(screen.getByText('Bracket')).toBeInTheDocument();
    expect(screen.getByText('Housing')).toBeInTheDocument();
    expect(screen.queryByText('No results match your search')).not.toBeInTheDocument();

    rerender(
      <DataTable
        columns={columns}
        data={[]}
        getRowKey={(r) => r.id}
        emptyMessage="No orders yet"
        searchPlaceholder="Search rows..."
        searchKeys={(r) => [r.name, r.material]}
      />
    );
    expect(screen.getByText('No orders yet')).toBeInTheDocument();
    expect(screen.queryByText('No results match your search')).not.toBeInTheDocument();
  });
});

