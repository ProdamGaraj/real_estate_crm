import apiClient from './axios';
import { getAccessToken } from './tokenStore';

/**
 * Минимальный интерфейс для планировки,
 * используемый внутри объекта недвижимости.
 */
export interface LayoutMini {
  id: number;
  name: string;
  main_layout_image: string | null;
  extra_layout_image: string | null;
  floor_plan_image: string | null;
  usp_image: string | null;
}

/**
 * Интерфейс для объекта недвижимости (квартира, паркинг и т.д.).
 */
export interface Property {
  id: number;
  unit_number: string;
  property_type: string;
  status: string;
  area: number;
  price: number;
  /** Валюта прайса проекта, в которой задана цена */
  price_currency?: string;
  floor: number;
  entrance: string | null;
  riser: string;
  has_finishing: boolean;
  layout: LayoutMini | null;
  description: string | null;
  active_deal_id: number | null;
  /** Расторгнутая сделка с невозвращёнными платежами, которая держит объект занятым */
  pending_refund_deal_id?: number | null;
  /** Действующая бронь объекта: статус «Бронь» сам по себе её не называет */
  active_booking_id?: number | null;
  /** Сколько броней ждёт очереди (действующая здесь не считается) */
  booking_queue_length?: number;
  /** До какого числа объект занят действующей бронью */
  booking_end_date?: string | null;
  /**
   * Цена из прайса, которая применится, когда объект перестанет быть
   * занятым. У свободного объекта всегда пустая
   */
  pending_price?: string | null;
}

/**
 * Минимальный интерфейс для проекта,
 * используемый внутри карточки дома.
 */
export interface ProjectMini {
  id: number;
  name: string;
}

// Полный интерфейс для детальной карточки дома, включая все поля
export interface BuildingDetail {
  id: number;
  name: string;
  project: ProjectMini;
  properties: Property[];
  building_type: { id: number; name: string; } | null;
  status: string;
  floors_count: number;
  ceiling_height: number | null;
  material: string;
  usp_1: string;
  usp_2: string;
  sales_start_date: string | null;
  gallery_images: BuildingImage[];
  cadastre_date_plan: string | null;
  logs: BuildingLogEntry[];
}

/** Запись журнала дома (BuildingLogSerializer) */
export interface BuildingLogEntry {
  id: number;
  user: string | null;
  action: string;
  created_at: string;
}

/**
* Получает детальную информацию об одном доме по его ID.
* @param projectId - ID проекта
* @param buildingId - ID дома
* @returns - Объект с детальной информацией о доме.
*/
export const getBuildingById = async ({ projectId, buildingId }: { projectId: number; buildingId: number }): Promise<BuildingDetail> => {
  const response = await apiClient.get(`/projects/${projectId}/buildings/${buildingId}/`);
  return response.data;
};

/**
* Загружает Excel-файл с объектами недвижимости на сервер.
* @param projectId - ID проекта
* @param buildingId - ID дома
* @param file - Загружаемый файл
* @returns - Ответ сервера со статусом загрузки.
*/
export const uploadProperties = async ({ projectId, buildingId, file }: { projectId: number; buildingId: number; file: File }): Promise<{ status: string }> => {
  const formData = new FormData();
  formData.append('file', file);

  // Токен берём из памяти: в localStorage его больше нет
  const accessToken = getAccessToken();

  // Используем native fetch для загрузки файла, чтобы избежать проблем с axios headers
  const response = await fetch(`/api/projects/${projectId}/buildings/${buildingId}/upload-properties/`, {
    method: 'POST',
    headers: {
      ...(accessToken ? { 'Authorization': `Bearer ${accessToken}` } : {}),
    },
    credentials: 'include',
    body: formData,
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(errorData.error || `Upload failed: ${response.status}`);
  }

  return response.json();
};

/**
 * Формирует URL для скачивания шаблона Excel для объектов.
 * @param projectId - ID проекта
 * @param buildingId - ID дома
 * @returns - Относительный URL (без /api, т.к. используется с apiClient).
 */
export const getPropertyTemplateUrl = (projectId: number, buildingId: number): string => {
  return `/projects/${projectId}/buildings/${buildingId}/download-template/`;
};
// Интерфейс для изображения в галерее дома
export interface BuildingImage {
  id: number;
  image: string;
  caption: string;
}
// Тип для данных при обновлении дома
export type BuildingUpdatePayload = Partial<Omit<BuildingDetail, 'id' | 'project' | 'properties' | 'gallery_images' | 'logs'>> & {
  /** Принимается сервером; в ответе вместо него приходит объект `building_type` */
  building_type_id?: number | null;
};
// Функция для обновления данных дома
export const updateBuilding = async ({ projectId, buildingId, payload }: { projectId: number; buildingId: number; payload: BuildingUpdatePayload }): Promise<BuildingDetail> => {
  const response = await apiClient.patch(`/projects/${projectId}/buildings/${buildingId}/`, payload);
  return response.data;
};

// Функция для загрузки изображения в галерею дома
export const uploadBuildingImage = async ({ projectId, buildingId, formData }: { projectId: number; buildingId: number; formData: FormData }): Promise<BuildingImage> => {
  const response = await apiClient.post(`/projects/${projectId}/buildings/${buildingId}/gallery/`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
};

// Функция для удаления дома
export const deleteBuilding = async ({ projectId, buildingId }: { projectId: number; buildingId: number }): Promise<void> => {
  await apiClient.delete(`/projects/${projectId}/buildings/${buildingId}/`);
};

// Функция для удаления изображения из галереи дома
export const deleteBuildingImage = async ({ projectId, buildingId, imageId }: { projectId: number; buildingId: number; imageId: number }): Promise<void> => {
  await apiClient.delete(`/projects/${projectId}/buildings/${buildingId}/gallery/${imageId}/`);
};