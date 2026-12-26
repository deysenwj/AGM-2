import type { FurnitureMaterial, FurnitureMaterialComponents } from '../types/furniture.js';

export interface FurnitureMaterialEntry {
  key: string;
  label: string;
  value: string;
}

const MATERIAL_LABELS: Record<string, string> = {
  primary: 'Material Utama',
  frame: 'Rangka',
  panel: 'Panel',
  acp: 'Panel',
  glass: 'Kaca',
  kaca: 'Kaca',
  top: 'Permukaan',
  permukaan: 'Permukaan',
  rangka: 'Rangka',
};

function normalizeMaterial(value: unknown): FurnitureMaterial | undefined {
  if (typeof value === 'string') {
    const normalized = value.trim();
    return normalized || undefined;
  }

  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return undefined;
  }

  const normalized: FurnitureMaterialComponents = {};

  for (const [rawKey, rawValue] of Object.entries(value as Record<string, unknown>)) {
    const key = rawKey.trim().toLowerCase();
    if (!key || typeof rawValue !== 'string' || !rawValue.trim()) continue;
    normalized[key] = rawValue.trim();
  }

  return Object.keys(normalized).length > 0 ? normalized : undefined;
}

export function getFurnitureMaterialEntries(value: unknown): FurnitureMaterialEntry[] {
  const material = normalizeMaterial(value);

  if (typeof material === 'string') {
    return [{ key: 'primary', label: 'Material Utama', value: material }];
  }

  if (!material) return [];

  return Object.entries(material)
    .filter((entry): entry is [string, string] => typeof entry[1] === 'string' && !!entry[1].trim())
    .map(([key, itemValue]) => ({
      key,
      label: MATERIAL_LABELS[key] || key.replace(/[_-]+/g, ' ').replace(/\b\w/g, char => char.toUpperCase()),
      value: itemValue.trim(),
    }));
}

export function formatFurnitureMaterial(value: unknown, separator = ' · '): string {
  const material = normalizeMaterial(value);

  if (typeof material === 'string') return material;
  if (!material) return '';

  return getFurnitureMaterialEntries(material)
    .map(entry => `${entry.label}: ${entry.value}`)
    .join(separator);
}

export function toLegacyFurnitureMaterialText(value: unknown): string | null {
  return formatFurnitureMaterial(value) || null;
}
