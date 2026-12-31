import { useState, useCallback, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useInternalQuoteStore, pricingConfigKey, rotationOf, isPriceStale } from '@/store/internalQuoteStore';
import { useStaffAuthStore } from '@/store/authStore';
import { InternalJobCard } from '@/components/internal/InternalJobCard';
import { CustomerSelector } from '@/components/internal/CustomerSelector';
import { LeaveOutPartDialog, type ExcludedPart } from '@/components/internal/LeaveOutPartDialog';
import {
  useMachinesQuery,
  useProcessesQuery,
  useMaterialsQuery,
  useInfillOptionsQuery,
  usePrecisionOptionsQuery,
  QUERY_KEYS,
} from '@/hooks/useReferenceData';
import type { AnalyzedFile, MaterialOption, PrecisionOption } from '@/types/customer';
import type { InternalPricing, SlicerOutput } from '@/types/internal';
import {
  FileText,
  Plus,
  Package,
  Save,
  Send,
  User,
  IndianRupee,
  Percent,
  MessageSquare,
  Loader2,
  AlertCircle,
  ArrowRight,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { uploadFiles, analyzeFile, calculatePrice, getAuthHeaders, extractErrorMessage } from '@/lib/api';
import { useInvalidateInternalData } from '@/hooks/useInternalData';
import { useSearchParams} from 'react-router-dom';
import { defaultQuoteMaterial } from '@/lib/defaultMaterial';
import { formatINR } from '@/lib/money';
import { toast } from '@/hooks/use-toast';
import { priceSourceFor } from '@/lib/priceSource';
import { useUploadConfig } from '@/hooks/useUploadConfig';
import { isUploadCancelled } from '@/lib/directUpload';
import { isTooLargeForEngines, isTooLargeForOneRequest, maxUploadBytes } from '@/lib/uploadLimits';
import { UploadProgressBar } from '@/components/upload/UploadProgressBar';

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';

const ACCEPTED_TYPES = ['.stl', '.step', '.stp', '.3mf', '.obj', '.iges', '.igs'];

export default function InternalQuoteBuilder() {
  const navigate = useNavigate();
  const {
    currentInternalQuote,
    createQuote,
    updateQuote,
    addItemsToQuote,
    removeItemFromQuote,
    updateItemConfig,
    calculateItemPricing,
    setItemAnalysis,
    updateItemPricing,
    overrideItemPrice,
    addCustomLineItem,
    setDiscount,
    recalculateTotals,
    sendToCustomer,
    updateItemFile,
    updateItemSlicerOutput,
  } = useInternalQuoteStore();

  // Reads migrated to useReferenceData.ts's react-query hooks (was
  // adminStore.ts's own independent fetch/localStorage-persisted store) —
  // same pattern already applied to InternalMachines/InternalMachineMaterials/
  // InternalMaterials/InternalInfill/InternalEngine. This component has no
  // machine/process/material/precision mutations of its own, so unlike
  // those pages there's no invalidate*() to wire up here.
  const { data: machines = [] } = useMachinesQuery();
  const { data: processes = [] } = useProcessesQuery();
  // materials/precisionOptions are read imperatively (via queryClient
  // .getQueryData below) everywhere they're used in this file, all inside
  // async callbacks that need the query cache's *current* value at the
  // exact moment they resolve — not whatever it was at the render when the
  // enclosing effect/handler was created. Calling the hooks here (data
  // intentionally unused) is still required so the fetch actually kicks
  // off; nothing else guarantees these two queries populate before this
  // page is the first one visited in a session. Mirrors the "always live"
  // semantics useAdminStore.getState() gave these call sites before this
  // migration.
  const { data: materials = [] } = useMaterialsQuery();
  const { data: infillOptions = [] } = useInfillOptionsQuery();
  const { data: precisionOptions = [] } = usePrecisionOptionsQuery();
  const queryClient = useQueryClient();
  const { invalidateQuotes, invalidateOrders, invalidateOrder } = useInvalidateInternalData();

  const [searchParams] = useSearchParams();
  const orderId = searchParams.get('orderId');

  // Reentrancy guard for saveQuoteToBackend — POST /api/quotes/ has no
  // idempotency (a straight `create` per item, no existing-row check), and
  // neither the top-bar nor sidebar Save/Send buttons were wired to a
  // disabled state, so a double-click (or clicking both button pairs,
  // which are simultaneously visible) fired two full unguarded calls and
  // created duplicate QuoteLineItem rows for the same order. A ref (not
  // state) so the check is synchronous even within the same click's event
  // tick, before a re-render could disable the buttons. Found live
  // 2026-08-19.
  const isSavingRef = useRef(false);

  const [isLoadingOrder, setIsLoadingOrder] = useState(false);
  const [orderProjectId, setOrderProjectId] = useState<string | null>(null);
  const [showAddLineItem, setShowAddLineItem] = useState(false);
  const [newLineItem, setNewLineItem] = useState({
    description: '',
    quantity: 1,
    unitPrice: 0,
    category: 'other' as const,
  });

  // A quote belongs to the order it was opened for. The builder used to keep
  // whatever quote was in memory: after quoting one order, "Approve & build
  // quote" on another showed (and would have saved) the first order's parts
  // against the second (2026-10-26). Same order: unsaved work is kept.
  useEffect(() => {
    const inMemory = useInternalQuoteStore.getState().currentInternalQuote;
    const fresh = !inMemory || (inMemory.sourceOrderId ?? null) !== (orderId ?? null);
    if (fresh) {
      createQuote(undefined, orderId ?? undefined);
    }
    
    if (orderId && (fresh || inMemory.items.length === 0)) {
      const fetchOrderForQuote = async () => {
        setIsLoadingOrder(true);
        try {
          const res = await fetch(`${BACKEND}/api/customers/orders/${orderId}`, {
            headers: getAuthHeaders(),
          });
          if (!res.ok) throw new Error('Failed to load order');
          const order = await res.json();
          if (order.projectId) setOrderProjectId(order.projectId);
          
          // Populate customer
          if (order.customer) {
            updateQuote({
              customer: {
                existingCustomerId: order.customerId || order.customer.id || '',
                name: order.customer.name || '',
                email: order.customer.email || '',
                company: order.customer.company || '',
              }
            });
          }
          
          // Map order items to AnalyzedFiles
          if (order.items && order.items.length > 0) {
            const mappedFiles: AnalyzedFile[] = order.items.map((item: any) => {
              const url = item.folderPath || item.jobItem?.file?.url || '';
              const fileName = item.fileName || item.jobItem?.file?.originalName || 'unknown.stl';
              // The priced upload's measured size; none for a part that was
              // never measured (it couldn't be sliced).
              const upload = item.quoteLine?.uploadedFile;
              
              return {
                id: item.id, // we can use the order item ID
                name: fileName,
                // The stored size (GET /customers/orders/{id}, file_sizes.py),
                // so a 300 MB part isn't previewed or downloaded here.
                size: item.fileSizeBytes || upload?.fileSizeBytes || 0,
                type: '.' + fileName.split('.').pop()?.toLowerCase(),
                url,
                uploadedAt: new Date(),
                geometryHash: upload?.geometryHash || '',
                volumeMm3: upload?.volumeMm3 || 0,
                surfaceAreaMm2: upload?.surfaceAreaMm2 || 0,
                boundingBox: upload?.volumeMm3
                  ? [upload.boundingBoxX || 0, upload.boundingBoxY || 0, upload.boundingBoxZ || 0]
                  : [10, 10, 10],
                triangleCount: upload?.triangleCount || 0,
                isManifold: upload?.isManifold ?? true,
                analysisStatus: 'ready' as const,
              };
            });
            
            // Priced below, part by part: a part with the customer's saved
            // slice keeps its price. Pricing every part here as well re-priced
            // them with placeholder settings, raced the saved price, and wrote
            // a stray quote line per part on every visit (2026-10-26).
            addItemsToQuote(mappedFiles, { price: false });

            order.items.forEach((item: any) => {
              const materials = queryClient.getQueryData<MaterialOption[]>(QUERY_KEYS.materials) ?? [];
              const precisionOptions = queryClient.getQueryData<PrecisionOption[]>(QUERY_KEYS.precisionOptions) ?? [];

              // If marked unprintable on order review, keep it unprintable and zeroed out
              const isUnprintable = item.cannotPrint === true;

              if (isUnprintable) {
                // reviewReason is the code 'cannot_print', not text to show;
                // the staff note is in operatorNotes.
                const displayReason = item.operatorNotes || 'Cannot be printed';
                useInternalQuoteStore.getState().setCannotPrint(item.id, true, displayReason);
                return;
              }

              // GET /api/customers/orders/{id} includes items.quoteLine —
              // the QuoteLineItem the customer's own /pricing/calculate
              // call persisted, carrying the real slicerJson (exact same
              // shape as SlicerOutput) and cost breakdown for the price
              // they were actually charged. Use it directly instead of
              // re-uploading/re-slicing: the customer already paid for a
              // real slice, redoing it here is redundant work against a
              // real CuraEngine call, and calculateItemPricing's mock
              // fallback (generateMockSlicerOutput) was producing near-zero
              // garbage numbers (0.0g mass, 0.00cm³ support) whenever
              // slicerOutput wasn't already set — found live 2026-08-19 on
              // a real internal quote screenshot.
              const quoteLine = item.quoteLine;
              const hasRealSlice = quoteLine?.slicerJson && Object.keys(quoteLine.slicerJson).length > 0;

              if (hasRealSlice) {
                const cfg = quoteLine.configJson || {};
                const matchedMaterial = quoteLine.materialId
                  ? materials.find((m) => m.id === quoteLine.materialId)
                  : (item.materialName ? materials.find((m) => m.name.toLowerCase() === item.materialName.toLowerCase()) : undefined);
                const defaultMaterialId = defaultQuoteMaterial(materials)?.id;
                const matchedPrecision = cfg.precisionId
                  ? precisionOptions.find(
                      (p) => p.id === cfg.precisionId || p.name.toLowerCase() === String(cfg.precisionId).toLowerCase()
                    )
                  : undefined;

                updateItemConfig(item.id, {
                  materialId: matchedMaterial?.id || defaultMaterialId,
                  color: quoteLine.color || item.color || 'White',
                  infillPercent: cfg.infillPercent ?? 20,
                  precisionId: matchedPrecision?.id,
                  quantity: item.quantity,
                  rotationXDeg: item.rotationXDeg ?? undefined,
                  rotationYDeg: item.rotationYDeg ?? undefined,
                  rotationZDeg: item.rotationZDeg ?? undefined,
                });

                const breakdown = {
                  material_cost: quoteLine.materialCost ?? 0,
                  machineTime_price: quoteLine.machineTimeCost ?? 0,
                  support_cost: quoteLine.supportCost ?? 0,
                  post_processing_cost: quoteLine.laborCost ?? 0,
                };
                const costSum =
                  breakdown.material_cost + breakdown.machineTime_price + breakdown.support_cost + breakdown.post_processing_cost;
                const marginPrice = Math.max(0, quoteLine.calculatedPrice - costSum);

                setItemAnalysis(item.id, quoteLine.slicerJson as SlicerOutput, {
                  quoteLineId: quoteLine.id,
                  calculatedPrice: quoteLine.calculatedPrice,
                  finalPrice: quoteLine.calculatedPrice,
                  breakdown,
                  margin_price: marginPrice,
                  marginPercent: costSum > 0 ? (marginPrice / costSum) * 100 : 0,
                  resolvedMachine: undefined,
                }, { provisional: Boolean(quoteLine.engineSnapshotJson?.provisional) });
                return;
              }

              // No linked QuoteLineItem with a real slice (legacy order, or
              // a line item added outside the normal pricing flow) — fall
              // back to the original re-slice/re-price. item.jobItem is the
              // old, entirely dead Job/JobItem/CartItem system (see
              // CLAUDE.md's P1 cleanup history) — always undefined for a
              // real order, so every field below that used to read from it
              // silently fell back to a wrong default (materials[0], a
              // hardcoded 20% infill). Match against the real, denormalized
              // OrderItem fields instead (materialName/infillLabel/
              // precisionLabel) — found live via issue #132.
              const matchedMaterial = item.materialName
                ? materials.find((m) => m.name.toLowerCase() === item.materialName.toLowerCase())
                : undefined;
              const defaultMaterialId = defaultQuoteMaterial(materials)?.id;

              const infillMatch = typeof item.infillLabel === 'string' ? item.infillLabel.match(/(\d+(?:\.\d+)?)/) : null;
              const infillPercent = infillMatch ? parseFloat(infillMatch[1]) : 20;

              const matchedPrecision = item.precisionLabel
                ? precisionOptions.find((p) => p.name.toLowerCase() === item.precisionLabel.toLowerCase())
                : undefined;

              updateItemConfig(item.id, {
                materialId: matchedMaterial?.id || defaultMaterialId,
                color: item.color || item.jobItem?.color || 'White',
                infillPercent,
                precisionId: matchedPrecision?.id,
                quantity: item.quantity,
                // The customer's original applied orientation, if any —
                // threaded into re-analyze below so it reproduces the same
                // slice instead of always using the raw upload orientation.
                rotationXDeg: item.rotationXDeg ?? undefined,
                rotationYDeg: item.rotationYDeg ?? undefined,
                rotationZDeg: item.rotationZDeg ?? undefined,
              });
              calculateItemPricing(item.id);
            });
          }
          
        } catch (err) {
          console.error("Error fetching order for quote:", err);
        } finally {
          setIsLoadingOrder(false);
        }
      };
      
      fetchOrderForQuote();
    }
  }, [orderId]);

  // Restored 2026-08-19 — the removal ("as requested", per this line's
  // previous comment) left "New quote" completely unable to start from a
  // fresh STL; the only path was an existing order/project. uploadFiles/
  // ACCEPTED_TYPES and the size limit were already imported/defined and unused.
  // Reuses handleAnalyzeItem below for the actual slice/DFM call — same
  // real analysis path an order/project-loaded item goes through, not a
  // separate one.
  const [isUploading, setIsUploading] = useState(false);
  // Direct uploads (backend DIRECT_UPLOAD_ENABLED): up to 300 MB, with progress.
  const uploadConfig = useUploadConfig();
  const maxFileBytes = maxUploadBytes(uploadConfig);
  const [uploadProgress, setUploadProgress] = useState<{ percent: number; loaded: number; total: number } | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);
  // Built from a customer's portal order or request: their details and part
  // list are theirs (#371, #373). Offline quotes are built by staff.
  const isPortalQuote = Boolean(orderId);
  // Parts of the customer's order this quote leaves out, each with the
  // reason the customer sees (LeaveOutPartDialog).
  const [excludedParts, setExcludedParts] = useState<ExcludedPart[]>([]);
  const [leavingOut, setLeavingOut] = useState<{ id: string; fileName: string; folderPath: string } | null>(null);

  const handleFilesSelected = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    const rejected: string[] = [];
    const validFiles = files.filter((f) => {
      const ext = '.' + (f.name.split('.').pop()?.toLowerCase() || '');
      if (!ACCEPTED_TYPES.includes(ext)) {
        rejected.push(`${f.name}: unsupported type (use ${ACCEPTED_TYPES.join(', ')})`);
        return false;
      }
      // 300 MB with direct uploads on, MAX_UPLOAD_BYTES (30 MB) otherwise.
      if (f.size > maxFileBytes) {
        rejected.push(`${f.name}: over the ${maxFileBytes / 1_000_000} MB upload limit`);
        return false;
      }
      return true;
    });
    if (rejected.length > 0) {
      // One toast shows at a time, so name every rejected file in it.
      toast({
        title: rejected.length === 1 ? "This file can't be added" : `${rejected.length} files can't be added`,
        description: rejected.join('; ') + '.',
        variant: 'destructive',
      });
    }
    if (validFiles.length === 0) return;

    setIsUploading(true);
    const controller = new AbortController();
    uploadAbortRef.current = controller;
    try {
      const uploadRes = await uploadFiles(validFiles, undefined, {
        signal: controller.signal,
        onProgress: (p) => setUploadProgress(p),
      });
      const newFiles: AnalyzedFile[] = uploadRes.files.map((f) => ({
        id: crypto.randomUUID(),
        name: f.original_name,
        size: f.size,
        type: '.' + (f.original_name.split('.').pop()?.toLowerCase() || 'stl'),
        url: f.url,
        uploadedAt: new Date(),
        geometryHash: f.geometryHash || '',
        volumeMm3: 0,
        surfaceAreaMm2: 0,
        boundingBox: [10, 10, 10] as [number, number, number],
        triangleCount: 0,
        isManifold: true,
        analysisStatus: 'ready' as const,
      }));
      // Not priced here: Analyse prices each part once, with its slice.
      // Pricing here too cost a second /pricing/calculate per part, and the
      // two results raced (Metorite 1559, #372).
      addItemsToQuote(newFiles, { price: false });
      // Immediately run a real slice for each new part — matching how an
      // order/project-loaded item is always handled, not left on
      // addItemsToQuote's instant mock estimate.
      for (const f of newFiles) {
        if (isTooLargeForEngines(f.size, uploadConfig) || isTooLargeForOneRequest(f.size)) {
          // Analyse would download it and send it to the slicer as bytes
          // in one request (413 over 30 MB). The price call needs neither:
          // the server slices its stored copy, or (at the auto-price limit
          // and over) answers that our team prices it by hand.
          calculateItemPricing(f.id);
          continue;
        }
        // If Analyse fails, price the part once on its own instead.
        handleAnalyzeItem(f.id, f.url, f.name).then((analysed) => { if (!analysed) calculateItemPricing(f.id); });
      }
    } catch (err: any) {
      if (isUploadCancelled(err)) {
        toast({ title: 'Upload cancelled' });
      } else {
        toast({ title: 'Upload failed', description: extractErrorMessage(err, 'Please try again.'), variant: 'destructive' });
      }
    } finally {
      uploadAbortRef.current = null;
      setUploadProgress(null);
      setIsUploading(false);
    }
  };

  const handleAddLineItem = () => {
    if (!newLineItem.description || newLineItem.unitPrice <= 0) return;

    addCustomLineItem({
      ...newLineItem,
      totalPrice: newLineItem.quantity * newLineItem.unitPrice,
    });

    setNewLineItem({ description: '', quantity: 1, unitPrice: 0, category: 'other' });
    setShowAddLineItem(false);
  };

  const handleAnalyzeItem = async (itemId: string, url: string, filename: string) => {
    try {
      const latestQuote = useInternalQuoteStore.getState().currentInternalQuote;
      const item = latestQuote?.items.find((i) => i.id === itemId);
      if (!item) throw new Error('Item not found in the current quote.');

      // Strip query params and extract the stored filename from the Supabase URL
      const urlWithoutQuery = url.split('?')[0];
      const storedFilename = urlWithoutQuery.split('/').pop() || '';

      if (!storedFilename) {
        throw new Error('Could not determine the stored filename from the file URL.');
      }

      // Fetch the file through our backend proxy to avoid CORS/permissions issues
      // The stored link as-is (full key + signature); staff auth also covers it.
      const proxyUrl = url.includes('/api/files/') ? `${BACKEND}${url.slice(url.indexOf('/api/files/'))}` : `${BACKEND}/api/files/${storedFilename}`;
      const response = await fetch(proxyUrl, {
        headers: getAuthHeaders(),
      });

      if (!response.ok) throw new Error(`Failed to download file: ${response.status} ${response.statusText}`);

      // Ensure the filename has the correct extension for the slicer service
      let finalFilename = filename;
      const storedExt = storedFilename.split('.').pop();
      if (storedExt && !finalFilename.toLowerCase().endsWith(`.${storedExt}`)) {
        finalFilename = `${filename}.${storedExt}`;
      }

      const blob = await response.blob();
      const file = new File([blob], finalFilename, { type: 'application/octet-stream' });

      // Resolve the item's actual config — previously this call ignored it
      // entirely and always sliced with analyzeFile's hardcoded defaults
      // (julia_basic/20%/0.2mm/normal) regardless of what the internal
      // user configured (fixed 2026-08-04). Also wires the real
      // Machine.nozzleSizeMm DB field into the slice for the first time —
      // previously nozzle size only ever came from a static profile file,
      // never the dashboard.
      const materials = queryClient.getQueryData<MaterialOption[]>(QUERY_KEYS.materials) ?? [];
      const precisionOptions = queryClient.getQueryData<PrecisionOption[]>(QUERY_KEYS.precisionOptions) ?? [];
      const selectedMaterial = materials.find((m) => m.id === item.config.materialId);
      const selectedPrecision = precisionOptions.find((p) => p.id === item.config.precisionId);
      const selectedMachine = machines.find((m) => m.id === item.config.machineId);
      const layerHeight = selectedPrecision?.layerHeight ?? 0.2;
      const qualityType = layerHeight < 0.15 ? 'high' : layerHeight > 0.25 ? 'draft' : 'normal';

      // Call slicer API — threads the customer's original applied
      // orientation (if any) through, so re-analyze reproduces the same
      // slice rather than always using the raw upload orientation. See
      // docs/TEAM-TASKS.md's 2026-08-13 entry: orientation alone can
      // change print time several-fold or send it to zero, so silently
      // dropping it here made re-analyzed prices diverge from what the
      // customer actually saw for reasons unrelated to the model itself.
      const result = await analyzeFile({
        file,
        printerId: selectedMachine?.slicerPrinterId || undefined,
        infillPercent: item.config.infillPercent,
        layerHeight,
        qualityType,
        supportEnabled: item.config.supportMode !== 'off',
        // .name is the DISPLAY label -- for materials seed_catalog.py had
        // to disambiguate (duplicate XML <material> tags collapsing onto
        // one name, e.g. all 4 carbon-fiber composites saying "Carbon
        // Fiber"), that's "PLA (PLA)"/"Carbon Fiber (CF-NYLON)", not a
        // real slicer-service material key -- sending it 400'd every
        // re-analyze for any material whose name needed disambiguating.
        // slicerMaterialKey is the real key (e.g. "pla"/"cf-nylon").
        // Found live 2026-08-28 via a backend log showing "Invalid
        // material id: 'PLA (PLA)'. No matching XML configuration found."
        materialKey: selectedMaterial?.slicerMaterialKey,
        nozzleSizeMm: selectedMachine?.nozzleDiameter,
        rotationXDeg: item.config.rotationXDeg,
        rotationYDeg: item.config.rotationYDeg,
        rotationZDeg: item.config.rotationZDeg,
      });

      // Update item with real geometry
      updateItemFile(itemId, {
        volumeMm3: result.geometry.volumeMm3,
        surfaceAreaMm2: result.geometry.surfaceAreaMm2,
        boundingBox: result.geometry.boundingBox as [number, number, number],
        triangleCount: result.geometry.triangleCount,
        isManifold: result.geometry.isManifold,
        geometryHash: result.geometry.geometryHash || '',
      });

      // Update item with actual slicer output to fix UI display
      updateItemSlicerOutput(itemId, result.slicer);
      return true;
    } catch (err: any) {
      console.error('Analyze failed:', err);
      toast({ title: "Couldn't analyze this file", description: extractErrorMessage(err, 'Try again, or price it by hand.'), variant: 'destructive' });
      return false;
    }
  };


  const saveQuoteToBackend = async (status: string) => {
    if (!currentInternalQuote) return null;
    if (isSavingRef.current) return null;
    isSavingRef.current = true;
    try {
      return await saveQuoteToBackendImpl(status);
    } finally {
      isSavingRef.current = false;
    }
  };

  const saveQuoteToBackendImpl = async (status: string) => {
    if (!currentInternalQuote) return null;

    const printableItems = currentInternalQuote.items.filter((i) => !i.cannotPrint);
    if (printableItems.length === 0) {
      throw new Error('At least one printable part is required to save a quote.');
    }

    // Use the logged-in user's ID from authStore as the createdById
    const authUser = useStaffAuthStore.getState().user;
    let createdById = authUser?.id || '';

    // Fallback: fetch first internal user if not authenticated
    if (!createdById) {
      try {
        const userRes = await fetch(`${BACKEND}/api/users/?limit=1`, {
          headers: getAuthHeaders(),
        }).catch(() => null);
        if (userRes && userRes.ok) {
          const userData = await userRes.json();
          if (userData.users && userData.users.length > 0) {
            createdById = userData.users[0].id;
          }
        }
      } catch (e) {
        console.warn("Could not fetch fallback user ID", e);
      }
    }

    // The quote's own customer, if known. Never guess: the backend links a
    // quote to its order's (or project's) customer when this is empty. This
    // used to fall back to the FIRST customer in the database, attaching the
    // quote to an unrelated customer (#375).
    const customerId = currentInternalQuote.customer?.existingCustomerId || undefined;
    
    // Map current items to the new QuoteLineItem schema. Always create as
    // 'draft' here, even when the caller wants 'sent' — POST /api/quotes/
    // is a plain create with no side effects (no email, no statusActorId),
    // and /api/quotes/{id}/send is the only endpoint that actually notifies
    // the customer and records who sent it. Creating rows pre-marked "sent"
    // used to skip that endpoint entirely, so no customer was ever emailed
    // and reviewedByStaff (customer.py:705, derived from statusActorId)
    // could never become true. See docs/TEAM-TASKS.md's 2026-08-13 entry.
    // Offline quote (not from a portal order/project): save the customer
    // staff typed in -- it used to live only in this page (#371).
    const offlineContact = !isPortalQuote && currentInternalQuote.customer?.email?.trim()
      ? {
          name: currentInternalQuote.customer.name || undefined,
          email: currentInternalQuote.customer.email.trim(),
          company: currentInternalQuote.customer.company || undefined,
        }
      : undefined;
    const cannotPrintExclusions: ExcludedPart[] = currentInternalQuote.items
      .filter((i) => i.cannotPrint)
      .map((i) => ({
        fileName: i.file.name,
        folderPath: i.file.url || '',
        reason: i.cannotPrintReason || 'Cannot be printed',
      }));
    const allExcludedParts = [
      ...excludedParts,
      ...cannotPrintExclusions.filter(
        (cp) => !excludedParts.some((ep) => ep.fileName === cp.fileName || (cp.folderPath && ep.folderPath === cp.folderPath))
      ),
    ];

    const payload = printableItems.map(i => ({
      customerId: customerId,
      customerContact: customerId ? undefined : offlineContact,
      orderId: orderId || undefined,
      projectId: orderProjectId || undefined,
      status: 'draft',
      quantity: i.config.quantity,
      folderPath: i.file.url,
      materialId: i.config.materialId || undefined,
      processId: i.config.processId || undefined,
      machineId: i.config.machineId || undefined,
      color: i.config.color,
      supportType: (i.config.supportMode ?? (i.config.supportType === 'none' ? 'off' : 'auto')) === 'off' ? 'none' : 'tree',
      supportDensity: i.config.supportDensity,
      internalNotes: i.config.internalNotes,
      
      calculatedPrice: i.pricing.calculatedPrice || i.pricing.finalPrice,
      taxAmount: currentInternalQuote.tax > 0 ? (currentInternalQuote.tax / printableItems.length) : 0,
      // Was a hardcoded flat 150.0 on every single line item regardless of
      // part count -- unlike taxAmount right above, which correctly spreads
      // the total across items.length, this repeated the same flat number
      // per part and got genuinely summed on the customer's quotes list
      // (CustomerQuotesPage.tsx), inflating a real ~₹40-80 shipment into
      // ₹150×N. Now uses this part's own real, weight-based estimate from
      // the same /pricing/calculate call everything else on this line
      // already comes from — falls back to 0 (visibly missing, not
      // silently wrong) if pricing hasn't resolved yet.
      shippingPrice: i.pricing.shippingPrice ?? 0,
      // A hand price has no cost split: saved as unknown, not ₹0.
      ...(i.pricing.overridePrice != null ? {} : {
        materialCost: i.pricing.breakdown?.material_cost,
        machineTimeCost: i.pricing.breakdown?.machineTime_price,
        supportCost: i.pricing.breakdown?.support_cost,
        laborCost: i.pricing.breakdown?.post_processing_cost,
      }),
      
      // Real slice figures only (never the made-up estimate), whole seconds
      // and layers: a print time of 10387.4 s made the server refuse the
      // whole quote with a 422 (2026-10-26).
      ...(i.slicerOutput && !i.slicerOutput.estimate ? {
        supportVolumeMm3: i.slicerOutput.supportVolumeMm3,
        infillVolumeMm3: i.slicerOutput.infillVolumeMm3,
        shellVolumeMm3: i.slicerOutput.shellVolumeMm3,
        printTimeSeconds: Math.round(i.slicerOutput.printTimeSeconds),
        filamentGrams: i.slicerOutput.filamentGrams,
        layers: Math.round(i.slicerOutput.layers),
      } : {}),
      
      engineSnapshotJson: i.pricing.engineSnapshotJson,
      engineVersion: i.pricing.engineVersion,
      // Saved with the line so a re-opened quote, the customer's quote page
      // and the order keep this part's orientation and settings (#369).
      configJson: {
        rotationXDeg: i.config.rotationXDeg ?? 0,
        rotationYDeg: i.config.rotationYDeg ?? 0,
        rotationZDeg: i.config.rotationZDeg ?? 0,
        infillPercent: i.config.infillPercent,
        precisionId: i.config.precisionId,
        materialId: i.config.materialId,
        ...(i.file?.name ? { fileName: i.file.name } : {}),
        // A price staff typed, not one from a slice; the server records who.
        priceSource: priceSourceFor(i.pricing.overridePrice),
        ...(allExcludedParts.length > 0 ? { excludedParts: allExcludedParts } : {}),
      },
    }));

    const customLineItemsPayload = (currentInternalQuote.customLineItems || []).map((c) => ({
      id: c.id,
      description: (c.description || '').trim(),
      category: c.category,
      quantity: c.quantity || 1,
      unitPrice: Number(c.unitPrice) || 0,
      totalPrice: Math.round((c.quantity || 1) * (Number(c.unitPrice) || 0) * 100) / 100,
    }));

    const res = await fetch(`${BACKEND}/api/quotes/`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({
        items: payload,
        customLineItems: customLineItemsPayload,
        discountPercent: currentInternalQuote.discountPercent || 0,
        discountReason: currentInternalQuote.discountReason?.trim() || undefined,
      }),
    });

    if (!res.ok) {
      // The server's reason, not just "HTTP 422".
      const body = await res.json().catch(() => null);
      const detail = typeof body?.detail === 'string' ? body.detail
        : Array.isArray(body?.detail) ? body.detail.map((d: any) => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join('; ')
        : '';
      throw new Error(detail ? `${detail} (HTTP ${res.status})` : `HTTP ${res.status}`);
    }
    const data = await res.json();
    const invalidateAffectedCaches = async () => {
      const tasks: Promise<unknown>[] = [Promise.resolve(invalidateQuotes())];
      if (orderId) {
        tasks.push(Promise.resolve(invalidateOrders()), Promise.resolve(invalidateOrder(orderId)));
      }
      await Promise.all(tasks);
    };

    if (status === 'sent') {
      const items = data.items || [];
      const groupIds = Array.from(new Set(items.map((it: any) => it.quoteGroupId).filter(Boolean)));
      
      const sendFailures: string[] = [];
      const noRecipient: string[] = [];
      
      if (groupIds.length > 0) {
        for (const groupId of groupIds as string[]) {
          try {
            const sendRes = await fetch(`${BACKEND}/api/quotes/groups/${groupId}/send`, {
              method: 'POST',
              headers: getAuthHeaders(),
            });
            if (!sendRes.ok) {
              sendFailures.push(groupId);
              continue;
            }
            const sendData = await sendRes.json().catch(() => null);
            if (sendData && sendData.emailSent === false) noRecipient.push(groupId);
          } catch {
            sendFailures.push(groupId);
          }
        }
      } else {
        const createdIds: string[] = items.map((it: any) => it.id).filter(Boolean);
        for (const id of createdIds) {
          try {
            const sendRes = await fetch(`${BACKEND}/api/quotes/${id}/send`, {
              method: 'POST',
              headers: getAuthHeaders(),
            });
            if (!sendRes.ok) {
              sendFailures.push(id);
              continue;
            }
            const sendData = await sendRes.json().catch(() => null);
            if (sendData && sendData.emailSent === false) noRecipient.push(id);
          } catch {
            sendFailures.push(id);
          }
        }
      }
      const totalSends = groupIds.length > 0 ? groupIds.length : items.length;
      if (sendFailures.length > 0) {
        // The quote IS saved. Leave the builder (below) rather than staying
        // with Send enabled: a second Send would POST a new quote group, and
        // for a quote with no order nothing cancels the first one, so the
        // customer could get it twice. Resend from the quote list instead.
        console.error(`Quote saved, but ${sendFailures.length}/${totalSends} item(s) failed to send:`, sendFailures);
        toast({
          title: 'Saved, but some parts were not sent',
          description: `Saved, but ${sendFailures.length} of ${totalSends} part(s) failed to send to the customer. Resend those from the quote list.`,
          variant: 'destructive',
          duration: Infinity, // the page moves to the quote list: this must not vanish on its own
        });
      } else if (noRecipient.length > 0) {
        toast({
          title: 'Saved, but nothing was emailed',
          description: `Marked sent, but ${noRecipient.length} of ${totalSends} part(s) have no customer email on file, so nothing was emailed. Set a customer for this quote and resend.`,
          variant: 'destructive',
          duration: Infinity, // the page moves to the quote list: this must not vanish on its own
        });
      }

    }

    // Refresh after sending (or after draft save) and await completion so
    // /dashboard/quotes never shows a newly sent quote as draft from stale cache.
    await invalidateAffectedCaches();

    // Saved: the next visit starts a new quote rather than re-saving this one.
    createQuote();
    navigate('/dashboard/quotes');
  };

  const handleSaveDraft = async () => {
    try {
      setIsSavingDraft(true);
      await saveQuoteToBackend('draft');
    } catch (err: any) {
      toast({
        title: "Couldn't save the draft",
        description: extractErrorMessage(err, 'Something went wrong. Try again.'),
        variant: 'destructive',
      });
    } finally {
      setIsSavingDraft(false);
    }
  };

  const handleSend = async () => {
    try {
      setIsSending(true);
      await saveQuoteToBackend('sent');
    } catch (err: any) {
      toast({
        title: "Couldn't send the quote",
        description: extractErrorMessage(err, 'Something went wrong. Try again.'),
        variant: 'destructive',
      });
    } finally {
      setIsSending(false);
    }
  };

  const [isCalculating, setIsCalculating] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [isSavingDraft, setIsSavingDraft] = useState(false);
  const isBusy = isCalculating || isSending || isSavingDraft;
  // A quote is sent only when every printable part has a price above ₹0, automatic
  // or entered by staff: a part that couldn't be sliced used to block Send
  // forever, or go out at ₹0. Unprintable parts are excluded from this check.
  const printableQuoteItems = (currentInternalQuote?.items ?? []).filter((i) => !i.cannotPrint);
  const everyPartPriced = printableQuoteItems.length > 0
    && printableQuoteItems.every((i) => (i.pricing.calculatedPrice || 0) > 0);
  // Parts whose settings changed since their price was made: their price is
  // out of date until Calculate, and a quote never goes out with one.
  const stalePriceParts = (currentInternalQuote?.items ?? []).filter(isPriceStale);

  const handleCalculate = async () => {
    if (!currentInternalQuote) return;

    // Only parts whose settings changed since they were priced: an unchanged
    // part would get the same price back, after a full slice of a large mesh
    // (165 s for one on 2026-10-26). A price staff typed stays as it is, and
    // a part with no real slice is priced by hand.
    const stale = stalePriceParts;
    if (stale.length === 0) return;

    const failed: string[] = [];
    try {
      setIsCalculating(true);

      // A few at a time, not one after another.
      const queue = [...stale];
      const repriceNext = async (): Promise<void> => {
        const item = queue.shift();
        if (!item) return;
        const configKey = pricingConfigKey(item.config);
        try {
          const priceData = await calculatePrice({
            uploadedFileId: item.file.url || item.file.name,
            config: {
              materialId: item.config.materialId,
              infillPercent: item.config.infillPercent,
              precisionId: item.config.precisionId,
              quantity: item.config.quantity,
              // Was missing entirely — the Machine dropdown in
              // InternalJobCard.tsx sets item.config.machineId, but this call
              // never forwarded it, so an explicit staff pick had zero effect
              // on the actual price: every internal quote silently
              // auto-selected regardless (found + fixed 2026-08-10). Empty
              // string ("Auto-assign") deliberately becomes undefined, not
              // "", so pricing.py's `if machine_id:` falls through to
              // auto-selection exactly like the no-override case.
              machineId: item.config.machineId || undefined,
              supportMode: item.config.supportMode ?? (item.config.supportType === 'none' ? 'off' : 'auto'),
              // Was missing here too — this is the "Recalculate All" bulk
              // path, a separate call site from internalQuoteStore.ts's own
              // calculateRealInternalPricing (issue #132).
              color: item.config.color,
              ...rotationOf(item.config),
            }
          });

          updateItemPricing(item.id, {
            // Per unit, like everywhere else (the quote line saves it and the
            // server multiplies by quantity). This was unit × quantity, so a
            // part ordered 3 times was saved at 9× its price.
            calculatedPrice: priceData.unit_price,
            finalPrice: priceData.total_price,
            breakdown: {
              material_cost: priceData.material_cost,
              machineTime_price: priceData.machineTime_price,
              support_cost: priceData.support_cost,
              post_processing_cost: priceData.post_processing_cost,
            },
            margin_price: priceData.margin_price,
            marginPercent: priceData.marginPercent,
            resolvedMachine: priceData.resolvedMachine,
            supportsRequired: priceData.supportsRequired,
            supportGrams: priceData.supportGrams,
            supportTimeSeconds: priceData.supportTimeSeconds,
            engineSnapshotJson: priceData.engineSnapshotJson,
            engineVersion: priceData.engineVersion,
            // With the slice this price came from, so the part saves its
            // layers and print time, not the earlier slice's (Metorite 1559).
          }, configKey, priceData.slicer);
        } catch (err) {
          console.warn(`Could not re-price "${item.file.name}":`, err);
          failed.push(item.file.name);
        }
        return repriceNext();
      };
      await Promise.all([repriceNext(), repriceNext(), repriceNext()]);
      if (failed.length > 0) {
        toast({ title: "Couldn't re-price some parts", description: `Could not re-price ${failed.join(', ')}. Their previous prices are kept; try again or price them by hand.`, variant: 'destructive' });
      }
    } finally {
      setIsCalculating(false);
    }
  };

  // Parts marked unprintable or priced by hand have no automated cost split:
  // the breakdown and the margin are the automatically priced printable parts',
  // and unprintable parts contribute ₹0 to all calculations.
  const autoPricedItems = (currentInternalQuote?.items ?? []).filter((i) => !i.cannotPrint && i.pricing.overridePrice == null);
  const handPricedItems = (currentInternalQuote?.items ?? []).filter((i) => !i.cannotPrint && i.pricing.overridePrice != null);
  const aggregateBreakdown = autoPricedItems.reduce((acc, item) => {
    const qty = item.config.quantity || 1;
    return {
      material_cost:    acc.material_cost    + (item.pricing?.breakdown?.material_cost    || 0) * qty,
      machineTime_price: acc.machineTime_price + (item.pricing?.breakdown?.machineTime_price || 0) * qty,
      support_cost:     acc.support_cost     + (item.pricing?.breakdown?.support_cost     || 0) * qty,
      post_processing_cost: acc.post_processing_cost + (item.pricing?.breakdown?.post_processing_cost || 0) * qty,
    };
  }, { material_cost: 0, machineTime_price: 0, support_cost: 0, post_processing_cost: 0 });

  // Only safe to edit directly when there's exactly one part — with
  // multiple parts, the field shows a SUM across items, but there is no
  // correct way to know which part(s) an edited total should redistribute
  // into. This used to silently dump the entire delta onto items[0] only,
  // corrupting whichever part happened to be first while the on-screen
  // total looked right. See docs/TEAM-TASKS.md's 2026-08-13 entry.
  const canEditAggregateBreakdown = (currentInternalQuote?.items.length ?? 0) === 1 && handPricedItems.length === 0;

  const handleUpdateBreakdown = (key: keyof InternalPricing['breakdown'], valStr: string) => {
    const newTotalValue = parseFloat(valStr);
    if (isNaN(newTotalValue) || !currentInternalQuote || currentInternalQuote.items.length === 0) return;
    if (!canEditAggregateBreakdown) return;

    const currentTotal = aggregateBreakdown?.[key] || 0;
    const diff = newTotalValue - currentTotal;
    if (diff === 0) return;
    
    const firstItem = currentInternalQuote.items[0];
    const qty = firstItem.config.quantity || 1;
    const diffPerUnit = diff / qty;
    
    const newBreakdown = {
      ...firstItem.pricing.breakdown,
      [key]: (firstItem.pricing.breakdown?.[key] || 0) + diffPerUnit
    };
    
    const marginMultiplier = 1 + (firstItem.pricing.marginPercent / 100);
    const diffFinalPerUnit = diffPerUnit * marginMultiplier;
    
    updateItemPricing(firstItem.id, {
      ...firstItem.pricing,
      breakdown: newBreakdown as any,
      // calculatedPrice and margin_price are PER UNIT; finalPrice is the
      // line total. Multiplying the unit fields by qty inflated them (#374).
      calculatedPrice: Math.max(0, firstItem.pricing.calculatedPrice + diffFinalPerUnit),
      finalPrice: Math.max(0, firstItem.pricing.finalPrice + (diffFinalPerUnit * qty)),
      margin_price: Math.max(0, firstItem.pricing.margin_price + (diffPerUnit * (firstItem.pricing.marginPercent / 100)))
    });
    
    setTimeout(() => {
      recalculateTotals();
    }, 50);
  };

  if (!currentInternalQuote || isLoadingOrder) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-8 w-8 animate-spin text-primary" />
        <span className="ml-2 text-muted-foreground">Loading quote data...</span>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="animate-fade-in">
          <div className="flex items-center gap-3 mb-1">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/10">
              <FileText className="h-5 w-5 text-primary" />
            </div>
            <div>
              <h1 className="text-3xl font-bold text-foreground">New quote</h1>
              <p className="text-sm text-muted-foreground font-mono">
                {currentInternalQuote.quoteNumber}
              </p>
            </div>
          </div>
        </div>
        <div className="flex gap-3">
          <button onClick={handleSaveDraft} disabled={isBusy} className="btn-secondary">
            {isSavingDraft ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            {isSavingDraft ? "Saving..." : "Save Draft"}
          </button>
          <button
            onClick={handleSend}
            disabled={isBusy || !everyPartPriced || stalePriceParts.length > 0}
            className="btn-primary group"
            title={stalePriceParts.length > 0 ? 'A price is out of date: Calculate first' : undefined}
          >
            {isSending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
            {isSending ? "Sending..." : "Send to Customer"}
            {!isSending && (
              <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
            )}
          </button>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main Content */}
        <div className="lg:col-span-2 space-y-6">
          {/* Customer Info */}
          <div className="card-industrial p-5 space-y-4">
            <h2 className="font-semibold text-foreground flex items-center gap-2">
              <User className="h-4 w-4 text-primary" />
              Customer Information
            </h2>
            {isPortalQuote && (
              <p className="text-xs text-muted-foreground -mt-2">
                From the customer's own {orderId ? 'order' : 'request'}; they keep these details up to date in their account.
              </p>
            )}
            {!isPortalQuote && (
              <CustomerSelector
                selectedCustomerId={currentInternalQuote.customer.existingCustomerId}
                onSelect={(customer) =>
                  updateQuote({
                    customer: {
                      existingCustomerId: customer.id,
                      name: customer.name,
                      company: customer.company || '',
                      email: customer.email,
                      phone: customer.phone || '',
                    },
                  })
                }
                onClear={() =>
                  updateQuote({
                    customer: {
                      existingCustomerId: undefined,
                      name: '',
                      company: '',
                      email: '',
                      phone: '',
                    },
                  })
                }
              />
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="quote-customer-name" className="text-sm font-medium text-foreground">
                  Customer Name *
                </label>
                <input
                  id="quote-customer-name"
                  name="customerName"
                  type="text"
                  value={currentInternalQuote.customer.name}
                  onChange={(e) =>
                    updateQuote({
                      customer: {
                        ...currentInternalQuote.customer,
                        name: e.target.value,
                        existingCustomerId: undefined,
                      },
                    })
                  }
                  readOnly={isPortalQuote}
                  className={cn('input-field mt-1.5', isPortalQuote && 'opacity-70 cursor-not-allowed')}
                  placeholder="John Doe"
                />
              </div>
              <div>
                <label htmlFor="quote-customer-company" className="text-sm font-medium text-foreground">Company</label>
                <input
                  id="quote-customer-company"
                  name="customerCompany"
                  type="text"
                  value={currentInternalQuote.customer.company || ''}
                  onChange={(e) =>
                    updateQuote({
                      customer: {
                        ...currentInternalQuote.customer,
                        company: e.target.value,
                        existingCustomerId: undefined,
                      },
                    })
                  }
                  readOnly={isPortalQuote}
                  className={cn('input-field mt-1.5', isPortalQuote && 'opacity-70 cursor-not-allowed')}
                  placeholder="Acme Corp"
                />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="quote-customer-email" className="text-sm font-medium text-foreground">Email *</label>
                <input
                  id="quote-customer-email"
                  name="customerEmail"
                  type="email"
                  value={currentInternalQuote.customer.email}
                  onChange={(e) =>
                    updateQuote({
                      customer: {
                        ...currentInternalQuote.customer,
                        email: e.target.value,
                        existingCustomerId: undefined,
                      },
                    })
                  }
                  readOnly={isPortalQuote}
                  className={cn('input-field mt-1.5', isPortalQuote && 'opacity-70 cursor-not-allowed')}
                  placeholder="customer@example.com"
                />
              </div>
            </div>
          </div>

          {/* File Upload / Items List */}
          <div className="card-industrial p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <Package className="h-4 w-4 text-primary" />
                Parts ({currentInternalQuote.items.length})
              </h2>
              {/* A portal order's parts are the customer's; staff add parts only
                  to offline quotes (#373). */}
              {!isPortalQuote && (
                <label className={cn('btn-secondary text-xs cursor-pointer', isUploading && 'opacity-50 pointer-events-none')}>
                  {isUploading ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3" />}
                  Add Part
                  <input
                    type="file"
                    multiple
                    accept={ACCEPTED_TYPES.join(',')}
                    className="hidden"
                    disabled={isUploading}
                    onChange={(e) => {
                      if (e.target.files?.length) handleFilesSelected(e.target.files);
                      e.target.value = '';
                    }}
                  />
                </label>
              )}
            </div>

            {uploadProgress && (
              <UploadProgressBar
                percent={uploadProgress.percent}
                loaded={uploadProgress.loaded}
                total={uploadProgress.total}
                onCancel={() => uploadAbortRef.current?.abort()}
              />
            )}

            {/* Job Items */}
            {currentInternalQuote.items.length > 0 && (
              <div className="space-y-4">
                {currentInternalQuote.items.map((item) => (
                  <InternalJobCard
                    key={item.id}
                    item={item}
                    machines={machines}
                    processes={processes}
                    materials={materials}
                    infillOptions={infillOptions}
                    precisionOptions={precisionOptions}
                    onRemove={() =>
                      isPortalQuote
                        ? setLeavingOut({ id: item.id, fileName: item.file.name, folderPath: item.file.url || '' })
                        : removeItemFromQuote(item.id)
                    }
                    onUpdateConfig={(config) => {
                      updateItemConfig(item.id, config);
                    }}
                    onAnalyze={async () => { await handleAnalyzeItem(item.id, item.file.url || '', item.file.name); }}
                    onOverridePrice={(unitPrice) => overrideItemPrice(item.id, unitPrice)}
                    onToggleCannotPrint={(cannotPrint) =>
                      useInternalQuoteStore.getState().setCannotPrint(item.id, cannotPrint)
                    }
                  />
                ))}
              </div>
            )}

            {excludedParts.length > 0 && (
              <div className="card-industrial p-4 space-y-2" data-testid="excluded-parts">
                <p className="text-sm font-semibold text-foreground">Not included in this quote</p>
                {excludedParts.map((p) => (
                  <p key={p.folderPath} className="text-xs text-muted-foreground">
                    <span className="font-medium text-foreground">{p.fileName}</span>: {p.reason}
                  </p>
                ))}
                <p className="text-[11px] text-muted-foreground">Reload the order to start over with every part.</p>
              </div>
            )}
            <LeaveOutPartDialog
              fileName={leavingOut?.fileName ?? null}
              onClose={() => setLeavingOut(null)}
              onConfirm={(reason) => {
                if (!leavingOut) return;
                setExcludedParts((prev) => [...prev, { fileName: leavingOut.fileName, folderPath: leavingOut.folderPath, reason }]);
                removeItemFromQuote(leavingOut.id);
                setLeavingOut(null);
              }}
            />

            {currentInternalQuote.items.length === 0 && (
              <label
                className={cn(
                  'flex flex-col items-center justify-center text-center py-8 border-2 border-dashed border-border rounded-lg cursor-pointer hover:border-primary/50 transition-colors',
                  isUploading && 'opacity-50 pointer-events-none'
                )}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (e.dataTransfer.files?.length) handleFilesSelected(e.dataTransfer.files);
                }}
              >
                {isUploading ? (
                  <Loader2 className="h-8 w-8 text-muted-foreground mx-auto mb-2 animate-spin" />
                ) : (
                  <Package className="h-8 w-8 text-muted-foreground mx-auto mb-2" />
                )}
                <p className="text-sm text-muted-foreground">
                  {isUploading ? 'Uploading…' : 'Drop an STL here, click to browse, or create a quote from an existing order.'}
                </p>
                <input
                  type="file"
                  multiple
                  accept={ACCEPTED_TYPES.join(',')}
                  className="hidden"
                  disabled={isUploading}
                  onChange={(e) => {
                    if (e.target.files?.length) handleFilesSelected(e.target.files);
                    e.target.value = '';
                  }}
                />
              </label>
            )}
          </div>

          {/* Custom Line Items */}
          <div className="card-industrial p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-foreground flex items-center gap-2">
                <IndianRupee className="h-4 w-4 text-primary" />
                Additional Services
              </h2>
              <button
                onClick={() => setShowAddLineItem(true)}
                className="btn-secondary text-xs"
              >
                <Plus className="h-3 w-3" />
                Add a charge
              </button>
            </div>

            {showAddLineItem && (
              <div className="p-4 rounded-lg bg-muted/30 border border-border space-y-3">
                <div className="grid gap-3 sm:grid-cols-4">
                  <div className="sm:col-span-2">
                    <input
                      type="text"
                      value={newLineItem.description}
                      onChange={(e) =>
                        setNewLineItem({ ...newLineItem, description: e.target.value })
                      }
                      className="input-field"
                      placeholder="Description"
                      aria-label="Charge description"
                      name="chargeDescription"
                    />
                  </div>
                  <div>
                    <input
                      type="number"
                      value={newLineItem.quantity}
                      onChange={(e) =>
                        setNewLineItem({
                          ...newLineItem,
                          quantity: parseInt(e.target.value) || 1,
                        })
                      }
                      className="input-field"
                      placeholder="Qty"
                      aria-label="Charge quantity"
                      name="chargeQuantity"
                      min={1}
                    />
                  </div>
                  <div>
                    <input
                      type="number"
                      value={newLineItem.unitPrice || ''}
                      onChange={(e) =>
                        setNewLineItem({
                          ...newLineItem,
                          unitPrice: parseFloat(e.target.value) || 0,
                        })
                      }
                      className="input-field"
                      placeholder="Price"
                      aria-label="Charge unit price"
                      name="chargeUnitPrice"
                    />
                  </div>
                </div>
                <div className="flex gap-2">
                  <select
                    value={newLineItem.category}
                    onChange={(e) =>
                      setNewLineItem({ ...newLineItem, category: e.target.value as any })
                    }
                    className="input-field"
                    aria-label="Charge type"
                    name="chargeCategory"
                  >
                    <option value="design">Design Fee</option>
                    <option value="assembly">Assembly</option>
                    <option value="finishing">Finishing</option>
                    <option value="shipping">Packing / freight extras</option>
                    <option value="rush">Rush Fee</option>
                    <option value="other">Other</option>
                  </select>
                  <button onClick={handleAddLineItem} className="btn-primary text-xs">
                    Add
                  </button>
                  <button
                    onClick={() => setShowAddLineItem(false)}
                    className="btn-secondary text-xs"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {currentInternalQuote.customLineItems.map((item) => (
              <div
                key={item.id}
                className="flex items-center gap-4 p-3 rounded-lg bg-muted/30"
              >
                <div className="flex-1">
                  <p className="text-sm font-medium text-foreground">{item.description}</p>
                  <p className="text-xs text-muted-foreground capitalize">
                    {item.category === 'shipping' ? 'Packing / freight extras' : item.category}
                  </p>
                </div>
                <span className="text-xs text-muted-foreground">×{item.quantity}</span>
                <span className="font-mono text-sm">{formatINR(item.totalPrice, false)}</span>
              </div>
            ))}
          </div>

          {/* Notes */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="card-industrial p-5 space-y-3">
              <h3 className="font-medium text-foreground flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-amber-700 dark:text-amber-500" />
                Internal Notes
              </h3>
              <textarea
                value={currentInternalQuote.internalNotes || ''}
                aria-label="Internal notes"
                name="internalNotes"
                onChange={(e) => updateQuote({ internalNotes: e.target.value })}
                className="input-field min-h-[100px] resize-none"
                placeholder="Notes visible only to team..."
              />
            </div>
            <div className="card-industrial p-5 space-y-3">
              <h3 className="font-medium text-foreground flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-primary" />
                Customer Notes
              </h3>
              <textarea
                value={currentInternalQuote.customerNotes || ''}
                aria-label="Customer notes"
                name="customerNotes"
                onChange={(e) => updateQuote({ customerNotes: e.target.value })}
                className="input-field min-h-[100px] resize-none"
                placeholder="Notes visible to customer..."
              />
            </div>
          </div>
        </div>

        {/* Sidebar - Pricing Summary */}
        <div className="space-y-4">
          <div className="card-industrial p-5 space-y-4 sticky top-6">
            <h2 className="font-semibold text-foreground">Quote Summary</h2>

            {/* Check if parts need analysis */}
            {/* A part priced by hand has no geometry (it couldn't be sliced),
                so "no geometry" kept this up after every part had a price. */}
            {printableQuoteItems.length === 0 ? (
              <div className="p-4 text-center text-muted-foreground bg-muted/50 rounded-lg text-sm flex flex-col items-center">
                <IndianRupee className="h-6 w-6 mb-2 opacity-50" />
                <p>Add a part to see the quote summary.</p>
                {(currentInternalQuote?.items.length ?? 0) > 0 && (
                  <p className="text-xs opacity-80 mt-1">Parts marked as can't print are left out of the quote.</p>
                )}
              </div>
            ) : !everyPartPriced ? (
              <div className="p-4 text-center text-amber-800 dark:text-amber-500 bg-amber-500/10 rounded-lg text-sm flex flex-col items-center">
                <AlertCircle className="h-6 w-6 mb-2 text-amber-700 dark:text-amber-500" />
                <p>Some parts don't have a price yet.</p>
                <p className="text-xs opacity-80 mt-1">Price every part to see the full summary.</p>
              </div>
            ) : (
              <>
                {/* Cost Breakdown */}
                <div className="space-y-3 pb-3 border-b border-border">
                  <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">Cost Breakdown</h3>
                  {!canEditAggregateBreakdown && autoPricedItems.length > 0 && (
                    <p className="text-[11px] text-muted-foreground -mt-1 mb-1" data-testid="breakdown-scope">
                      {handPricedItems.length > 0
                        ? `Sum across the ${autoPricedItems.length} automatically priced part${autoPricedItems.length === 1 ? '' : 's'} — edit costs per-part below, not here.`
                        : `Sum across ${currentInternalQuote.items.length} parts — edit costs per-part below, not here.`}
                    </p>
                  )}
                  {[
                    { label: 'Material Cost',   key: 'material_cost'    as const },
                    { label: 'Machine Time',    key: 'machineTime_price' as const },
                    { label: 'Support Cost',    key: 'support_cost'     as const },
                    { label: 'Post-Processing', key: 'post_processing_cost' as const },
                  ].map(({ label, key }) => (
                    <div key={key} className="flex justify-between items-center text-sm">
                      <span className="text-muted-foreground">{label}</span>
                      <div className="flex items-center gap-1">
                        <span className="text-muted-foreground">₹</span>
                        <input
                          type="number"
                          step="0.01"
                          className="input-field w-20 py-1 px-2 h-7 text-right font-mono disabled:opacity-60 disabled:cursor-not-allowed"
                          defaultValue={aggregateBreakdown?.[key]?.toFixed(2) || '0.00'}
                          onBlur={(e) => handleUpdateBreakdown(key, e.target.value)}
                          disabled={!canEditAggregateBreakdown}
                          title={!canEditAggregateBreakdown ? 'Sum across multiple parts — edit per-part instead' : undefined}
                          key={`${key}-${aggregateBreakdown?.[key]}`} // Re-render when value changes
                        />
                      </div>
                    </div>
                  ))}
                  {handPricedItems.length > 0 && (
                    <div className="flex justify-between items-start gap-3 text-sm pt-2 border-t border-dashed border-border" data-testid="hand-priced-total">
                      <span className="text-muted-foreground">
                        Priced by hand
                        <span className="block text-[11px]">
                          {handPricedItems.map((i) => i.file.name).join(', ')}: a price you set, with no cost split
                        </span>
                      </span>
                      <span className="font-mono shrink-0">{formatINR(currentInternalQuote.handPricedTotal ?? 0, false)}</span>
                    </div>
                  )}
                </div>
                {/* Items breakdown */}
                <div className="space-y-2 text-sm">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">
                      Parts ({currentInternalQuote.items.filter((i) => !i.cannotPrint).length})
                    </span>
                    <span className="font-mono">
                      {formatINR(currentInternalQuote.items
                        .filter((i) => !i.cannotPrint)
                        .reduce((sum, item) => sum + item.pricing.finalPrice, 0), false)}
                    </span>
                  </div>
                  {currentInternalQuote.customLineItems.length > 0 && (
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">Additional Services</span>
                      <span className="font-mono">
                        {formatINR(currentInternalQuote.customLineItems
                          .reduce((sum, item) => sum + item.totalPrice, 0), false)}
                      </span>
                    </div>
                  )}
                  <div className="flex justify-between pt-2 border-t border-border">
                    <span className="text-muted-foreground">Subtotal</span>
                    <span className="font-mono font-medium">
                      {formatINR(currentInternalQuote.subtotal, false)}
                    </span>
                  </div>
                </div>

                {/* Discount */}
                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground flex items-center gap-2">
                    <Percent className="h-3 w-3" />
                    Discount
                  </label>
                  <div className="flex gap-2">
                    <input
                      type="number"
                      value={currentInternalQuote.discountPercent || ''}
                      onChange={(e) => setDiscount(parseFloat(e.target.value) || 0)}
                      className="input-field w-20"
                      placeholder="0"
                      min={0}
                      max={100}
                    />
                    <span className="flex items-center text-muted-foreground">%</span>
                  </div>
                  {currentInternalQuote.discountPercent > 0 && (
                    <input
                      type="text"
                      value={currentInternalQuote.discountReason || ''}
                      onChange={(e) => updateQuote({ discountReason: e.target.value })}
                      className="input-field text-xs"
                      placeholder="Reason for discount..."
                    />
                  )}
                </div>

                {/* Totals: margin is already inside the prices, so it is
                    shown under the total, not as a line that adds up (#374). */}
                <div className="space-y-2 text-sm pt-4 border-t border-border">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Subtotal</span>
                    <span className="font-mono">{formatINR(currentInternalQuote.subtotal, false)}</span>
                  </div>
                  {currentInternalQuote.discount > 0 && (
                    <div className="flex justify-between text-success">
                      <span>Discount ({currentInternalQuote.discountPercent}%)</span>
                      <span className="font-mono">
                        -{formatINR(currentInternalQuote.discount, false)}
                      </span>
                    </div>
                  )}
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">GST (18%)</span>
                    <span className="font-mono">{formatINR(currentInternalQuote.tax, false)}</span>
                  </div>
                </div>

                <div className="pt-4 border-t border-border">
                  <div className="flex justify-between items-center">
                    <span className="font-semibold text-foreground">Total</span>
                    <span className="font-mono font-bold text-2xl text-foreground">
                      {formatINR(currentInternalQuote.total, false)}
                    </span>
                  </div>
                  <div
                    className={cn(
                      'mt-2 flex justify-between text-xs',
                      currentInternalQuote.margin < 0 ? 'text-destructive' : 'text-success'
                    )}
                    title="Already included in the prices above. After any discount; % is a markup on cost."
                  >
                    <span>
                      Your margin (included in the price{currentInternalQuote.discount > 0 ? ', after discount' : ''})
                      {handPricedItems.length > 0 && (
                        <span className="block text-[11px] opacity-80" data-testid="margin-scope">
                          On the automatically priced parts; hand prices are not in it
                        </span>
                      )}
                    </span>
                    <span className="font-mono">
                      {formatINR(currentInternalQuote.margin, false)} ({currentInternalQuote.marginPercent.toFixed(0)}% on cost)
                    </span>
                  </div>
                </div>
              </>
            )}

            <div className="space-y-2 pt-4">
              <button 
                onClick={handleCalculate} 
                disabled={isBusy || !everyPartPriced} 
                className="w-full btn-primary"
                title={everyPartPriced ? '' : 'Every part needs a price before the quote is sent'}
              >
                {isCalculating ? (
                  <Loader2 className="h-4 w-4 animate-spin mx-auto" />
                ) : (
                  <>
                    <IndianRupee className="h-4 w-4 mr-2" />
                    Calculate
                  </>
                )}
              </button>
              <button
                onClick={handleSend}
                disabled={isBusy || !everyPartPriced || stalePriceParts.length > 0}
                className="w-full btn-primary"
                title={!everyPartPriced
                  ? 'Every part needs a price before the quote is sent'
                  : stalePriceParts.length > 0
                    ? `${stalePriceParts.map((i) => i.file.name).join(', ')}: price out of date (settings changed, or not yet from a real slice). Calculate first`
                    : ''}
              >
                {isSending ? (
                  <Loader2 className="h-4 w-4 animate-spin mx-auto" />
                ) : (
                  <>
                    <Send className="h-4 w-4 mr-2" />
                    Save & Send to Customer
                  </>
                )}
              </button>
              <button onClick={handleSaveDraft} disabled={isBusy} className="w-full btn-secondary">
                {isSavingDraft ? (
                  <Loader2 className="h-4 w-4 animate-spin mx-auto" />
                ) : (
                  <>
                    <Save className="h-4 w-4 mr-2" />
                    Save as Draft
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
