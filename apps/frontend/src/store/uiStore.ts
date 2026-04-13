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
  
  // Notifications
  notifications: Notification[];
  
  // Loading states
  isUploading: boolean;
  uploadProgress: number;
  isCalculating: boolean;
}

interface Notification {
  id: string;
  type: 'success' | 'error' | 'warning' | 'info';
  title: string;
  message?: string;
  duration?: number;
}

interface UIActions {
  // Sidebar
  toggleSidebar: () => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  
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
  
  // Notifications
  addNotification: (notification: Omit<Notification, 'id'>) => void;
  removeNotification: (id: string) => void;
  clearNotifications: () => void;
  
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
  
  notifications: [],
  
  isUploading: false,
  uploadProgress: 0,
  isCalculating: false,

  // Sidebar
  toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
  setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),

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

  // Notifications
  addNotification: (notification) =>
    set((state) => ({
      notifications: [
        ...state.notifications,
        { ...notification, id: crypto.randomUUID() },
      ],
    })),
  removeNotification: (id) =>
    set((state) => ({
      notifications: state.notifications.filter((n) => n.id !== id),
    })),
  clearNotifications: () => set({ notifications: [] }),

  // Loading states
  setUploading: (isUploading, progress = 0) => set({ isUploading, uploadProgress: progress }),
  setCalculating: (isCalculating) => set({ isCalculating }),
}));
