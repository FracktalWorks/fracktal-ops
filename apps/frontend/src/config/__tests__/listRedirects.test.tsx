import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation, useRoutes } from 'react-router-dom';
import { ordersAndQuotesRedirects } from '../listRedirects';

// All Quotes merged into Orders & quotes (task 1537): its old URLs open the
// Needs a quote tab. These are the route objects App.tsx mounts. (A data
// router's fetch Request trips jsdom's AbortSignal, so this uses useRoutes.)
function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname + loc.search}</p>;
}

function Routes() {
  return useRoutes([...ordersAndQuotesRedirects, { path: '/dashboard/orders', element: <Where /> }]);
}

describe('old All Quotes URLs', () => {
  it.each(['/dashboard/quotes', '/dashboard/quotes?filter=needs_quote', '/internal/quotes'])(
    '%s redirects to /dashboard/orders?stage=needs_quote',
    (path) => {
      render(<MemoryRouter initialEntries={[path]}><Routes /></MemoryRouter>);
      expect(screen.getByTestId('where')).toHaveTextContent(/^\/dashboard\/orders\?stage=needs_quote$/);
    },
  );
});
