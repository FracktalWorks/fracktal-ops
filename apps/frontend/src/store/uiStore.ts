import { create } from 'zustand';

// ===========================================
// UI STORE - Drawer states, modals, sidebars
// ===========================================

interface DrawerState {
  isOpen: boolean;
  itemId: string | null;
}

interface ModalState {
  isOpen: boolean;
  data?: unknown;
}

interface UIState {
  // Sidebar
  sidebarCollapsed: boolean;
  
  // Customer drawers
  configDrawer: DrawerState;
  
  // Internal drawers
  internalConfigDrawer: DrawerState;
  priceOverrideDrawer: DrawerState;
  
  // Modals
  confirmModal: ModalState & { 
    title?: string; 
    message?: string; 
    onConfirm?: () => void;
  };
  filePreviewModal: ModalState & { fileUrl?: string; fileName?: string };

  // Notifications Popover
  notificationPopoverOpen: boolean;

  // Loading states
  isUploading: boolean;
  uploadProgress: number;
  isCalculating: boolean;
}

interface UIActions {
  // Sidebar
  toggleSidebar: () => void;
  setSidebarCollapsed: (collapsed: boolean) => void;

  // Notifications Popover
  setNotificationPopoverOpen: (open: boolean) => void;
  toggleNotificationPopover: () => void;
  
  // Config drawer (customer)
  openConfigDrawer: (itemId: string) => void;
  closeConfigDrawer: () => void;
  
  // Internal config drawer
  openInternalConfigDrawer: (itemId: string) => void;
  closeInternalConfigDrawer: () => void;
  
  // Price override drawer
  openPriceOverrideDrawer: (itemId: string) => void;
  closePriceOverrideDrawer: () => void;
  
  // Confirm modal
  openConfirmModal: (title: string, message: string, onConfirm: () => void) => void;
  closeConfirmModal: () => void;
  
  // File preview modal
  openFilePreview: (fileUrl: string, fileName: string) => void;
  closeFilePreview: () => void;
  
  // Loading states
  setUploading: (isUploading: boolean, progress?: number) => void;
  setCalculating: (isCalculating: boolean) => void;
}

export const useUIStore = create<UIState & UIActions>((set) => ({
  // Initial state
  sidebarCollapsed: false,
  
  configDrawer: { isOpen: false, itemId: null },
  internalConfigDrawer: { isOpen: false, itemId: null },
  priceOverrideDrawer: { isOpen: false, itemId: null },
  
  confirmModal: { isOpen: false },
  filePreviewModal: { isOpen: false },

  notificationPopoverOpen: false,

  isUploading: false,
  uploadProgress: 0,
  isCalculating: false,

  // Sidebar
  toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),

  // Notifications Popover
  setNotificationPopoverOpen: (open) => set({ notificationPopoverOpen: open }),
  toggleNotificationPopover: () => set((state) => ({ notificationPopoverOpen: !state.notificationPopoverOpen })),

  // Config drawer (customer)
  openConfigDrawer: (itemId) => set({ configDrawer: { isOpen: true, itemId } }),
  closeConfigDrawer: () => set({ configDrawer: { isOpen: false, itemId: null } }),

  // Internal config drawer
  openInternalConfigDrawer: (itemId) => set({ internalConfigDrawer: { isOpen: true, itemId } }),
  closeInternalConfigDrawer: () => set({ internalConfigDrawer: { isOpen: false, itemId: null } }),

  // Price override drawer
  openPriceOverrideDrawer: (itemId) => set({ priceOverrideDrawer: { isOpen: true, itemId } }),
  closePriceOverrideDrawer: () => set({ priceOverrideDrawer: { isOpen: false, itemId: null } }),

  // Confirm modal
  openConfirmModal: (title, message, onConfirm) =>
    set({ confirmModal: { isOpen: true, title, message, onConfirm } }),
  closeConfirmModal: () => set({ confirmModal: { isOpen: false } }),

  // File preview modal
  openFilePreview: (fileUrl, fileName) =>
    set({ filePreviewModal: { isOpen: true, fileUrl, fileName } }),
  closeFilePreview: () => set({ filePreviewModal: { isOpen: false } }),

  // Loading states
  setUploading: (isUploading, progress = 0) => set({ isUploading, uploadProgress: progress }),
  setCalculating: (isCalculating) => set({ isCalculating }),
}));
