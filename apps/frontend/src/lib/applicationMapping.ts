// Application → Sub-Application → Valid Processes mapping
// Process names match the 'name' field in the admin store

/**
 * Process IDs (matched by name substring against admin store processes)
 * FDM, SLS, HP MJF, SLA 3D, Vacuum casting
 */
export const PROCESS_KEYS = ['FDM', 'SLS', 'HP MJF', 'SLA', 'Vacuum'] as const;
export type ProcessKey = typeof PROCESS_KEYS[number];

/** Maps a ProcessKey keyword to a display label */
export const PROCESS_LABELS: Record<ProcessKey, string> = {
  FDM: 'FDM',
  SLS: 'SLS',
  'HP MJF': 'HP MJF',
  SLA: 'SLA 3D',
  Vacuum: 'Vacuum Casting',
};

/** Which processes are FDM (shows infill slider) */
export const FDM_KEYS: ProcessKey[] = ['FDM'];

export interface SubApplication {
  id: string;
  label: string;
  /** Process keys that are valid for this sub-application */
  processes: ProcessKey[];
  /** Which process to default to (first one if not specified) */
  defaultProcess: ProcessKey;
}

export interface ApplicationCategory {
  id: string;
  label: string;
  icon: string; // emoji
  description: string;
  subApplications: SubApplication[];
}

export const APPLICATION_CATEGORIES: ApplicationCategory[] = [
  {
    id: 'prototype',
    label: 'Prototype',
    icon: '🔩',
    description: 'General prototyping and proof-of-concept parts',
    subApplications: [
      {
        id: 'prototype',
        label: 'Prototype',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA', 'Vacuum'],
        defaultProcess: 'FDM',
      },
      {
        id: 'packaging_prototype',
        label: 'Packaging Prototype',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA', 'Vacuum'],
        defaultProcess: 'FDM',
      },
    ],
  },
  {
    id: 'functional_testing',
    label: 'Functional Testing',
    icon: '⚙️',
    description: 'Parts that will undergo load, stress or mechanical testing',
    subApplications: [
      {
        id: 'functional_testing',
        label: 'Functional Testing',
        processes: ['FDM', 'HP MJF', 'Vacuum'],
        defaultProcess: 'HP MJF',
      },
    ],
  },
  {
    id: 'art_miniature',
    label: 'Art & Miniature',
    icon: '🎨',
    description: 'High-detail artistic models, figurines and display pieces',
    subApplications: [
      {
        id: 'research_tools',
        label: 'Research Tools',
        processes: ['SLS', 'SLA'],
        defaultProcess: 'SLA',
      },
      {
        id: 'art_installation',
        label: 'Art Installation',
        processes: ['SLS', 'SLA'],
        defaultProcess: 'SLA',
      },
      {
        id: 'miniature',
        label: 'Miniature',
        processes: ['SLS', 'SLA'],
        defaultProcess: 'SLA',
      },
    ],
  },
  {
    id: 'fluid',
    label: 'Fluid',
    icon: '💧',
    description: 'Parts that interact with fluids, channels or flow systems',
    subApplications: [
      {
        id: 'fluid',
        label: 'Fluid',
        processes: ['SLS'],
        defaultProcess: 'SLS',
      },
    ],
  },
  {
    id: 'cost_sensitive',
    label: 'Cost Sensitive',
    icon: '💰',
    description: 'Budget-friendly production with optimized material use',
    subApplications: [
      {
        id: 'low_volume',
        label: 'Low Volume',
        processes: ['FDM', 'HP MJF'],
        defaultProcess: 'FDM',
      },
      {
        id: 'lightweight',
        label: 'Lightweight Components',
        processes: ['FDM', 'HP MJF'],
        defaultProcess: 'HP MJF',
      },
      {
        id: 'cost_sensitive',
        label: 'Cost Sensitive',
        processes: ['FDM', 'HP MJF'],
        defaultProcess: 'FDM',
      },
    ],
  },
  {
    id: 'complex_assembly',
    label: 'Complex Assembly',
    icon: '🏗️',
    description: 'Multi-part assemblies, tooling, jigs and fixtures',
    subApplications: [
      {
        id: 'complex_assembly',
        label: 'Complex Assembly',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA'],
        defaultProcess: 'SLS',
      },
      {
        id: 'jigs_fixtures',
        label: 'Jigs & Fixtures',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA'],
        defaultProcess: 'FDM',
      },
      {
        id: 'master_patterns',
        label: 'Master Patterns',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA'],
        defaultProcess: 'SLA',
      },
      {
        id: 'automotive',
        label: 'Automotive Parts',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA'],
        defaultProcess: 'HP MJF',
      },
      {
        id: 'robotics',
        label: 'Robotics & Automation',
        processes: ['FDM', 'SLS', 'HP MJF', 'SLA'],
        defaultProcess: 'HP MJF',
      },
    ],
  },
  {
    id: 'modeling',
    label: 'Modeling',
    icon: '🖼️',
    description: 'Conceptual models, architectural and anatomical visualizations',
    subApplications: [
      {
        id: 'concept_modeling',
        label: 'Concept Modeling',
        processes: ['FDM', 'SLA'],
        defaultProcess: 'FDM',
      },
      {
        id: 'anatomical',
        label: 'Anatomical Models',
        processes: ['FDM', 'SLA'],
        defaultProcess: 'SLA',
      },
    ],
  },
  {
    id: 'end_use_production',
    label: 'End Use Production',
    icon: '🏭',
    description: 'Parts intended for direct end-use or production deployment',
    subApplications: [
      {
        id: 'end_use_production',
        label: 'End Use Production',
        processes: ['FDM', 'SLS'],
        defaultProcess: 'SLS',
      },
    ],
  },
  {
    id: 'medical_housing',
    label: 'Medical Housing',
    icon: '🏥',
    description: 'Enclosures and housings for medical or laboratory devices',
    subApplications: [
      {
        id: 'medical_housing',
        label: 'Medical Housing',
        processes: ['Vacuum'],
        defaultProcess: 'Vacuum',
      },
    ],
  },
];

/**
 * Given an array of process objects from the admin store, find one whose
 * name contains the given ProcessKey keyword.
 */
export function matchProcess(
  storeProcesses: Array<{ id: string; name: string }>,
  key: ProcessKey
): { id: string; name: string } | undefined {
  return storeProcesses.find((p) =>
    p.name.toLowerCase().includes(key.toLowerCase())
  );
}

/**
 * Get recommended processes for a set of selected sub-application IDs.
 * Returns the union of all valid processes, ordered by how many
 * sub-applications support them (most-supported first).
 */
export function getRecommendedProcesses(subAppIds: string[]): ProcessKey[] {
  const freq: Partial<Record<ProcessKey, number>> = {};

  for (const subId of subAppIds) {
    for (const cat of APPLICATION_CATEGORIES) {
      const sub = cat.subApplications.find((s) => s.id === subId);
      if (sub) {
        for (const pk of sub.processes) {
          freq[pk] = (freq[pk] ?? 0) + 1;
        }
      }
    }
  }

  return (Object.keys(freq) as ProcessKey[]).sort(
    (a, b) => (freq[b] ?? 0) - (freq[a] ?? 0)
  );
}
