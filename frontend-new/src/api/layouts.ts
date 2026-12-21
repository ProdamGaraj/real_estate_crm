import apiClient from './axios';

/**
 * Тип для объекта планировки, как он приходит с бэкенда.
 */
export interface Layout {
  id: number;
  name: string;
  main_layout_image: string | null;
  extra_layout_image: string | null;
  floor_plan_image: string | null;
  usp_image: string | null;
}

/**
 * Получает список всех планировок для конкретного дома.
 */
export const getLayouts = async ({ projectId, buildingId }: { projectId: number, buildingId: number }): Promise<Layout[]> => {
  const response = await apiClient.get(`/projects/${projectId}/buildings/${buildingId}/layouts/`);
  return response.data;
};

/**
 * Обновляет (загружает изображение) для конкретной планировки.
 * @param buildingId - ID дома
 * @param layoutId - ID планировки
 * @param formData - FormData с файлом (например, { main_layout_image: File })
 */
export const updateLayoutImage = async ({ projectId, buildingId, layoutId, formData }: { projectId: number, buildingId: number, layoutId: number, formData: FormData }): Promise<Layout> => {
  const response = await apiClient.patch(`/projects/${projectId}/buildings/${buildingId}/layouts/${layoutId}/`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return response.data;
};

/**
 * Удаляет изображение у планировки (устанавливает поле в null).
 */
export const deleteLayoutImage = async ({ projectId, buildingId, layoutId, fieldName }: { projectId: number, buildingId: number, layoutId: number, fieldName: string }): Promise<Layout> => {
  // Отправляем JSON с null для указанного поля
  const response = await apiClient.patch(`/projects/${projectId}/buildings/${buildingId}/layouts/${layoutId}/`, {
    [fieldName]: null
  });
  return response.data;
};

/**
 * Результат массовой загрузки планировок
 */
export interface BulkUploadResult {
  message: string;
  uploaded: number;
  errors_count: number;
  created_layouts: string[];
  details: {
    success: Array<{
      file: string;
      layout: string;
      field: string;
      created: boolean;
    }>;
    errors: Array<{
      file: string;
      error: string;
    }>;
    created_layouts: string[];
  };
}

/**
 * Массовая загрузка изображений планировок.
 * Формат имени файла: {layout_name}_{image_type}.{ext}
 * Где image_type: main, extra, floor, usp
 * 
 * @param buildingId - ID дома
 * @param files - Массив файлов для загрузки
 */
export const bulkUploadLayoutImages = async ({ projectId, buildingId, files }: { projectId: number, buildingId: number, files: File[] }): Promise<BulkUploadResult> => {
  const formData = new FormData();
  files.forEach(file => {
    formData.append('files', file);
  });
  
  const response = await apiClient.post(`/projects/${projectId}/buildings/${buildingId}/layouts/bulk-upload/`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return response.data;
};