import apiClient from './axios';
import { setAccessToken } from './tokenStore';
import type { UserAccount } from './permissions';
import type { Role } from '../utils/permissions';

/** Профиль в ответе входа и «me»: учётная запись, компания и отдел — вложенными объектами */
export interface AuthUserProfile {
  id: number;
  user?: UserAccount;
  is_system_admin: boolean;
  company?: { id: number; name: string } | null;
  department?: { id: number; name: string } | null;
  roles: Role[];
}

// Интерфейсы для аутентификации
export interface LoginCredentials {
  username: string;
  password: string;
}

export interface LoginResponse {
  access: string;
  /** refresh не приходит в теле: он лежит в httpOnly-cookie */
  user: AuthUserProfile;
}

export interface PasswordResetRequest {
  email: string;
}

export interface PasswordResetConfirm {
  uid: string;
  token: string;
  new_password: string;
}

// Тип для формы логина (алиас для совместимости)
export type LoginPayload = LoginCredentials;

// Вход пользователя
export const login = async (credentials: LoginCredentials): Promise<LoginResponse> => {
  const response = await apiClient.post('/permissions/auth/login/', credentials);
  return response.data;
};

// Алиас для совместимости
export const loginUser = login;

// Выход пользователя. Refresh-токен сервер берёт из cookie сам.
export const logout = async (): Promise<void> => {
  await apiClient.post('/permissions/auth/logout/', {});
};

// Запрос на восстановление пароля
export const passwordResetRequest = async (data: PasswordResetRequest): Promise<{ message: string }> => {
  const response = await apiClient.post('/permissions/auth/password-reset/', data);
  return response.data;
};

// Подтверждение сброса пароля
export const passwordResetConfirm = async (data: PasswordResetConfirm): Promise<{ message: string }> => {
  const response = await apiClient.post('/permissions/auth/password-reset/confirm/', data);
  return response.data;
};

// Получение актуального профиля текущего пользователя
export const fetchCurrentUser = async (): Promise<AuthUserProfile> => {
  const response = await apiClient.get('/permissions/me/');
  return response.data;
};

/**
 * Обновление access-токена.
 *
 * Refresh-токен не передаётся: браузер сам отправляет httpOnly-cookie,
 * а сервер возвращает только новый access.
 *
 * Обновление одно на всё приложение, кто бы его ни вызвал — восстановление
 * сессии или перехватчик после 401. При ротации первый ответ обесценивает
 * прежний refresh-токен: второй параллельный запрос получил бы отказ,
 * и пользователя выбросило бы на страницу входа.
 */
let refreshPromise: Promise<{ access: string }> | null = null;

export const refreshAccessToken = (): Promise<{ access: string }> => {
  if (!refreshPromise) {
    refreshPromise = apiClient.post('/token/refresh/', {})
      .then((response) => {
        setAccessToken(response.data.access);
        return response.data;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
};