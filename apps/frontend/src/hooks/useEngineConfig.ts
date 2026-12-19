import { useEffect, useState } from 'react';
import axios from 'axios';
import { useStaffAuthStore } from '@/store/authStore';
import { extractErrorMessage } from '@/lib/api';
import { toast } from '@/hooks/use-toast';
import type {
  BacktestResult,
  Charge,
  DfmRule,
  EngineSetting,
  ProcessParameter,
} from '@/components/internal/engine/types';

// Same default as lib/api.ts: the backend mounts these under /api (#557).
const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';
export const ENGINE_API_BASE = `${API_BASE_URL}/internal/engine`;

const engineApi = axios.create({ baseURL: ENGINE_API_BASE });
engineApi.interceptors.request.use((config) => {
  const token = useStaffAuthStore.getState().token;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

export interface CreateParameterInput {
  processFamily: string;
  processId: string | null;
  key: string;
  value: number;
  unit: string | null;
  description: string;
}

export interface CreateRuleInput {
  processFamily: string;
  processId: string | null;
  check: string;
  threshold: number | null;
  severity: string;
  action: string;
  materialId: string | null;
}

export interface CreateChargeInput {
  name: string;
  processFamily: string;
  processId: string | null;
  trigger: string;
  chargeType: string;
  amount: number;
}

export function useEngineConfig() {
  const [settings, setSettings] = useState<EngineSetting[]>([]);
  const [parameters, setParameters] = useState<ProcessParameter[]>([]);
  const [rules, setRules] = useState<DfmRule[]>([]);
  const [charges, setCharges] = useState<Charge[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      setLoadError(null);
      try {
        const [s, p, r, c] = await Promise.all([
          engineApi.get('/settings'),
          engineApi.get('/process-parameters'),
          engineApi.get('/dfm-rules'),
          engineApi.get('/charges'),
        ]);
        if (!active) return;
        setSettings(s.data.settings || []);
        setParameters(p.data.parameters || []);
        setRules(r.data.rules || []);
        setCharges(c.data.charges || []);
      } catch (err: any) {
        if (!active) return;
        setLoadError(extractErrorMessage(err, 'Failed to load engine configuration'));
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    return () => {
      active = false;
    };
  }, []);

  const saveSetting = async (key: string, value: number) => {
    await engineApi.patch(`/settings/${key}`, { value });
    setSettings((prev) => prev.map((x) => (x.key === key ? { ...x, value } : x)));
  };

  const saveParameterValue = async (id: string, value: number) => {
    await engineApi.patch(`/process-parameters/${id}`, { value });
    setParameters((prev) => prev.map((x) => (x.id === id ? { ...x, value } : x)));
  };

  const createParameter = async (payload: CreateParameterInput) => {
    const res = await engineApi.post('/process-parameters', payload);
    setParameters((prev) => [...prev, res.data.parameter]);
  };

  const saveRuleThreshold = async (id: string, threshold: number) => {
    await engineApi.patch(`/dfm-rules/${id}`, { threshold });
    setRules((prev) => prev.map((x) => (x.id === id ? { ...x, threshold } : x)));
  };

  const patchRule = async (id: string, patch: Partial<Pick<DfmRule, 'action' | 'isActive'>>) => {
    try {
      await engineApi.patch(`/dfm-rules/${id}`, patch);
      setRules((prev) => prev.map((x) => (x.id === id ? { ...x, ...patch } : x)));
    } catch (err: any) {
      toast({
        title: 'Failed to update DFM rule',
        description: extractErrorMessage(err, 'Could not save DFM rule change.'),
        variant: 'destructive',
      });
    }
  };

  const createRule = async (payload: CreateRuleInput) => {
    const res = await engineApi.post('/dfm-rules', payload);
    setRules((prev) => [...prev, res.data.rule]);
  };

  const saveChargeAmount = async (id: string, amount: number) => {
    await engineApi.patch(`/charges/${id}`, { amount });
    setCharges((prev) => prev.map((x) => (x.id === id ? { ...x, amount } : x)));
  };

  const patchChargeActive = async (id: string, isActive: boolean) => {
    try {
      await engineApi.patch(`/charges/${id}`, { isActive });
      setCharges((prev) => prev.map((x) => (x.id === id ? { ...x, isActive } : x)));
    } catch (err: any) {
      toast({
        title: 'Failed to update charge',
        description: extractErrorMessage(err, 'Could not save charge status.'),
        variant: 'destructive',
      });
    }
  };

  const createCharge = async (payload: CreateChargeInput) => {
    const res = await engineApi.post('/charges', payload);
    setCharges((prev) => [...prev, res.data.charge]);
  };

  const runBacktest = async (orderItemId: string): Promise<BacktestResult> => {
    const res = await engineApi.post('/backtest', { orderItemId });
    return res.data;
  };

  return {
    settings,
    parameters,
    rules,
    charges,
    loading,
    loadError,
    saveSetting,
    saveParameterValue,
    createParameter,
    saveRuleThreshold,
    patchRule,
    createRule,
    saveChargeAmount,
    patchChargeActive,
    createCharge,
    runBacktest,
  };
}
