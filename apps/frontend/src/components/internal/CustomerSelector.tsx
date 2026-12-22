import { useEffect, useId, useRef, useState } from 'react';
import { Loader2, Search, X } from 'lucide-react';
import { searchCustomers, type CustomerSearchResult } from '@/lib/api';
import { cn } from '@/lib/utils';

interface CustomerSelectorProps {
  selectedCustomerId?: string;
  onSelect: (customer: CustomerSearchResult) => void;
  onClear: () => void;
}

export function CustomerSelector({
  selectedCustomerId,
  onSelect,
  onClear,
}: CustomerSelectorProps) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<CustomerSearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const listboxId = useId();
  const inputId = useId();

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      abortRef.current?.abort();
      setResults([]);
      setLoading(false);
      setError(null);
      setActiveIndex(-1);
      return;
    }

    const requestId = ++requestIdRef.current;
    const timer = window.setTimeout(async () => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      setError(null);
      setIsOpen(true);

      try {
        const data = await searchCustomers(trimmed, { limit: 10, signal: controller.signal });
        if (requestId !== requestIdRef.current) return;
        setResults(data.customers);
        setActiveIndex(data.customers.length > 0 ? 0 : -1);
      } catch (err: unknown) {
        const errObj = err as { code?: string; name?: string };
        if (
          errObj?.code === 'ERR_CANCELED' ||
          errObj?.name === 'AbortError' ||
          errObj?.name === 'CanceledError'
        ) {
          return;
        }
        if (requestId !== requestIdRef.current) return;
        setResults([]);
        setError('Failed to search customers. Please try again.');
      } finally {
        if (requestId === requestIdRef.current) {
          setLoading(false);
        }
      }
    }, 300);

    return () => {
      window.clearTimeout(timer);
    };
  }, [query]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleSelectCustomer = (customer: CustomerSearchResult) => {
    onSelect(customer);
    setQuery(customer.company ? `${customer.name} (${customer.company})` : customer.name);
    setIsOpen(false);
    setActiveIndex(-1);
  };

  const handleClearAll = () => {
    abortRef.current?.abort();
    requestIdRef.current += 1;
    setQuery('');
    setResults([]);
    setError(null);
    setLoading(false);
    setIsOpen(false);
    setActiveIndex(-1);
    onClear();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Escape') {
      setIsOpen(false);
      return;
    }
    if (!isOpen || results.length === 0) {
      if (e.key === 'Enter') {
        e.preventDefault();
      }
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1) % results.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((prev) => (prev <= 0 ? results.length - 1 : prev - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < results.length) {
        handleSelectCustomer(results[activeIndex]);
      }
    }
  };

  const trimmedQuery = query.trim();
  const showDropdown = isOpen && trimmedQuery.length >= 2;
  const activeOptionId =
    showDropdown && activeIndex >= 0 && activeIndex < results.length
      ? `${listboxId}-option-${results[activeIndex].id}`
      : undefined;

  return (
    <div ref={containerRef} className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={inputId} className="text-sm font-medium text-foreground">
          Existing Customer
        </label>
        <div className="flex items-center gap-2">
          <span
            data-testid="customer-assignment-mode"
            className={cn(
              'px-2 py-0.5 rounded-md text-[11px] font-medium border',
              selectedCustomerId
                ? 'bg-primary/10 text-primary border-primary/30'
                : 'bg-muted/50 text-muted-foreground border-border',
            )}
          >
            {selectedCustomerId ? 'Selected existing customer' : 'Manual entry'}
          </span>
          {(selectedCustomerId || query) && (
            <button
              type="button"
              onClick={handleClearAll}
              className="text-xs text-muted-foreground hover:text-foreground transition-colors"
            >
              Clear selection
            </button>
          )}
        </div>
      </div>

      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
        <input
          id={inputId}
          type="text"
          role="combobox"
          aria-expanded={showDropdown}
          aria-controls={listboxId}
          aria-activedescendant={activeOptionId}
          aria-autocomplete="list"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            if (e.target.value.trim().length >= 2) {
              setIsOpen(true);
            } else {
              setIsOpen(false);
            }
          }}
          onFocus={() => {
            if (trimmedQuery.length >= 2) {
              setIsOpen(true);
            }
          }}
          onKeyDown={handleKeyDown}
          placeholder="Search existing customers..."
          className="input-field w-full pl-9 pr-9 rounded-md"
        />
        {loading ? (
          <Loader2 className="absolute right-3 top-1/2 -translate-y-1/2 h-4 w-4 animate-spin text-muted-foreground" />
        ) : (
          (query || selectedCustomerId) && (
            <button
              type="button"
              aria-label="Clear customer search"
              onClick={handleClearAll}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          )
        )}

        {showDropdown && (
          <div
            id={listboxId}
            role="listbox"
            className="absolute z-50 mt-1 w-full rounded-md border border-border bg-card shadow-md max-h-64 overflow-y-auto"
          >
            {loading && (
              <div className="px-3 py-2.5 text-xs text-muted-foreground flex items-center gap-2">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Searching customers...
              </div>
            )}
            {!loading && error && (
              <div className="px-3 py-2.5 text-xs text-destructive" role="alert">
                {error}
              </div>
            )}
            {!loading && !error && results.length === 0 && (
              <div className="px-3 py-2.5 text-xs text-muted-foreground">
                No customers found
              </div>
            )}
            {!loading && !error && results.map((c, idx) => (
              <button
                key={c.id}
                id={`${listboxId}-option-${c.id}`}
                type="button"
                role="option"
                aria-selected={idx === activeIndex}
                onClick={() => handleSelectCustomer(c)}
                className={cn(
                  'w-full text-left px-3 py-2 border-b border-border/50 last:border-b-0 transition-colors',
                  idx === activeIndex ? 'bg-primary/10 text-foreground' : 'hover:bg-muted/50',
                )}
              >
                <p className="text-sm font-medium text-foreground">{c.name}</p>
                <p className="text-xs text-muted-foreground">
                  {[c.company, c.email, c.phone].filter(Boolean).join(' · ')}
                </p>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

