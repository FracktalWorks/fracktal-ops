import { useEffect, useRef, useState } from 'react';

interface AnimatedNumberOptions {
  durationMs?: number;
  decimals?: number;
}

export function useAnimatedNumber(value: number, options: AnimatedNumberOptions = {}) {
  const { durationMs = 500, decimals = 2 } = options;
  const [displayValue, setDisplayValue] = useState(value);
  const frameRef = useRef<number | null>(null);
  const startTimeRef = useRef<number | null>(null);
  const lastValueRef = useRef(value);
  const startValueRef = useRef(value);
  const targetValueRef = useRef(value);

  useEffect(() => {
    targetValueRef.current = value;
    startValueRef.current = lastValueRef.current;
    startTimeRef.current = null;

    if (frameRef.current) {
      window.cancelAnimationFrame(frameRef.current);
    }

    const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);

    const animate = (timestamp: number) => {
      if (startTimeRef.current === null) {
        startTimeRef.current = timestamp;
      }

      const elapsed = timestamp - startTimeRef.current;
      const progress = Math.min(elapsed / durationMs, 1);
      const easedProgress = easeOutCubic(progress);
      const next = startValueRef.current + (targetValueRef.current - startValueRef.current) * easedProgress;
      lastValueRef.current = next;

      setDisplayValue(Number(next.toFixed(decimals)));

      if (progress < 1) {
        frameRef.current = window.requestAnimationFrame(animate);
      }
    };

    frameRef.current = window.requestAnimationFrame(animate);

    return () => {
      if (frameRef.current) {
        window.cancelAnimationFrame(frameRef.current);
      }
    };
  }, [value, durationMs, decimals]);

  return displayValue;
}