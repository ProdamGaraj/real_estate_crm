import { useEffect, useRef, useState } from 'react';
import type { DeepPartial, FieldValues, UseFormWatch } from 'react-hook-form';

/**
 * Значение с задержкой — для фильтров, которые не ведутся через react-hook-form.
 *
 * Поля ввода при этом остаются мгновенными: на экране значение меняется сразу,
 * а запрос к серверу уходит один, когда пользователь закончил печатать. Для
 * этого в ключ запроса передаётся не само состояние фильтров, а отложенное.
 *
 * @param value значение, за которым следим (состояние фильтров)
 * @param delay задержка в миллисекундах
 */
export function useDebouncedValue<T>(value: T, delay = 300): T {
  const [delayed, setDelayed] = useState(value);

  useEffect(() => {
    const timer = setTimeout(() => setDelayed(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);

  return delayed;
}

/**
 * Применяет значения формы фильтров с задержкой — одним запросом вместо
 * запроса на каждый введённый символ.
 *
 * Во всех разделах со фильтрами стоял один и тот же неработающий приём:
 *
 * ```ts
 * watch((value) => {
 *   const timer = setTimeout(() => setFilters(value), 300);
 *   return () => clearTimeout(timer);   // это значение никто не использует
 * });
 * ```
 *
 * `WatchObserver` в react-hook-form объявлен как `=> void`: возвращаемую
 * функцию библиотека не вызывает, поэтому ни один таймер не отменялся. Каждый
 * символ заводил свой таймер, и все они срабатывали — слово из пяти букв
 * означало пять смен фильтра и пять запросов к серверу подряд.
 *
 * Здесь таймер живёт в замыкании эффекта и сбрасывается при каждом вводе,
 * а также при размонтировании раздела.
 *
 * @param watch  `watch` из `useForm` формы фильтров
 * @param apply  что делать с готовыми значениями (обычно `setFilters`)
 * @param delay  задержка в миллисекундах
 */
export function useDebouncedWatch<T extends FieldValues>(
  watch: UseFormWatch<T>,
  apply: (value: DeepPartial<T>) => void,
  delay = 300,
): void {
  // Обработчик держим в ref: иначе новая функция на каждом рендере
  // переподписывала бы форму и сбрасывала текущий таймер
  const applyRef = useRef(apply);
  useEffect(() => {
    applyRef.current = apply;
  }, [apply]);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const subscription = watch((value) => {
      clearTimeout(timer);
      timer = setTimeout(() => applyRef.current(value), delay);
    });
    return () => {
      clearTimeout(timer);
      subscription.unsubscribe();
    };
  }, [watch, delay]);
}
