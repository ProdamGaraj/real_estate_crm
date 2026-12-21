import apiClient from './axios';

export interface PropertyPayload {
  status?: 'SELECTION' | 'RESERVE';
  description?: string;
}

export interface PropertyLogEntry {
  id: number;
  user: string | null;
  action: string;
  created_at: string;
}

export interface PropertyLogPage {
  results: PropertyLogEntry[];
  /** Курсор следующей, более старой порции; null — история закончилась */
  nextCursor: string | null;
}

/** Порция журнала объекта, от новых к старым. `cursor` — из предыдущей порции */
export const getPropertyLogs = async ({ projectId, buildingId, propertyId, cursor }: { projectId: number, buildingId: number, propertyId: number, cursor?: string | null }): Promise<PropertyLogPage> => {
  const response = await apiClient.get(`/projects/${projectId}/buildings/${buildingId}/properties/${propertyId}/logs/`, {
    params: cursor ? { cursor } : undefined,
  });
  const next: string | null = response.data.next;
  return {
    results: response.data.results,
    nextCursor: next ? new URL(next, 'http://local').searchParams.get('cursor') : null,
  };
};

export const updateProperty = async ({ projectId, buildingId, propertyId, payload }: { projectId: number, buildingId: number, propertyId: number, payload: PropertyPayload }): Promise<void> => {
  await apiClient.patch(`/projects/${projectId}/buildings/${buildingId}/properties/${propertyId}/`, payload);
};