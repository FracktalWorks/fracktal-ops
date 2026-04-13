import { cn } from '@/lib/utils';
import { Check } from 'lucide-react';

interface ConfigOption {
  id: string;
  name: string;
  description?: string;
  color?: string;
  available?: boolean;
}

interface ConfigSelectorProps<T extends ConfigOption> {
  label: string;
  options: T[];
  value: T | null;
  onChange: (value: T) => void;
  renderExtra?: (option: T) => React.ReactNode;
}

export function ConfigSelector<T extends ConfigOption>({
  label,
  options,
  value,
  onChange,
  renderExtra,
}: ConfigSelectorProps<T>) {
  return (
    <div className="space-y-3">
      <label className="text-sm font-medium text-foreground">{label}</label>
      <div className="grid gap-2">
        {options.map((option) => {
          const isSelected = value?.id === option.id;
          const isDisabled = option.available === false;

          return (
            <button
              key={option.id}
              onClick={() => !isDisabled && onChange(option)}
              disabled={isDisabled}
              className={cn(
                'flex items-center gap-3 rounded-lg border p-3 text-left transition-all',
                isSelected
                  ? 'border-primary bg-primary/10 shadow-glow'
                  : 'border-border bg-card hover:border-primary/50 hover:bg-muted/50',
                isDisabled && 'opacity-50 cursor-not-allowed'
              )}
            >
              {option.color && (
                <div
                  className="h-4 w-4 rounded-full ring-2 ring-background"
                  style={{ backgroundColor: option.color }}
                />
              )}
              <div className="flex-1 min-w-0">
                <p className="font-medium text-foreground">{option.name}</p>
                {option.description && (
                  <p className="text-xs text-muted-foreground truncate">
                    {option.description}
                  </p>
                )}
                {renderExtra && renderExtra(option)}
              </div>
              {isSelected && (
                <div className="flex h-5 w-5 items-center justify-center rounded-full bg-primary">
                  <Check className="h-3 w-3 text-primary-foreground" />
                </div>
              )}
              {isDisabled && !isSelected && (
                <span className="text-xs text-muted-foreground">Unavailable</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
