"""
Какие файлы принимаем от пользователей и как их потом отдаём.

Файлы открываются с того же домена, что и CRM. Страница .html или картинка
.svg с внутренним скриптом, загруженная «как документ», исполнилась бы от
имени открывшего её сотрудника. Поэтому защиты две, и каждой достаточно:

* загрузка — только известные типы документов (`validate_upload`);
* отдача — в браузере открываются лишь типы из `INLINE_TYPES`, остальное
  скачивается (см. `media_access.serve_media`). Она же закрывает файлы,
  попавшие на диск раньше или в обход проверки.
"""

import os

from django.conf import settings
from django.core.exceptions import ValidationError

# Открываются прямо в браузере. Тип задан явно, а не угадан по имени:
# ничего исполняемого (html, svg, xml, js) здесь быть не должно
INLINE_TYPES = {
    'pdf': 'application/pdf',
    # Изображения — только растровые
    'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'jfif': 'image/jpeg',
    'png': 'image/png', 'gif': 'image/gif', 'webp': 'image/webp',
    'bmp': 'image/bmp', 'ico': 'image/x-icon', 'avif': 'image/avif',
    'tif': 'image/tiff', 'tiff': 'image/tiff',
    'heic': 'image/heic', 'heif': 'image/heif',
    # Видео прикладывают к расторжениям, аудио — записи звонков
    'mp4': 'video/mp4', 'm4v': 'video/mp4', 'mov': 'video/quicktime', 'webm': 'video/webm',
    'mp3': 'audio/mpeg', 'm4a': 'audio/mp4', 'aac': 'audio/aac', 'wav': 'audio/wav',
    'ogg': 'audio/ogg', 'oga': 'audio/ogg', 'opus': 'audio/ogg', 'amr': 'audio/amr',
}

# Принимаются, но только скачиваются
DOWNLOAD_EXTENSIONS = frozenset({
    'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'odt', 'ods', 'rtf', 'txt', 'csv',
    'zip', 'rar', '7z', '3gp', 'avi', 'mkv',
})

UPLOAD_EXTENSIONS = frozenset(INLINE_TYPES) | DOWNLOAD_EXTENSIONS


def file_extension(name) -> str:
    """Расширение без точки в нижнем регистре; пустая строка, если его нет."""
    return os.path.splitext(str(name or ''))[1].lower().lstrip('.')


def upload_error(upload):
    """Текст отказа для загружаемого файла или None, если его можно принять."""
    extension = file_extension(getattr(upload, 'name', ''))
    if extension in UPLOAD_EXTENSIONS:
        limit = settings.MAX_UPLOAD_SIZE
        if (getattr(upload, 'size', 0) or 0) > limit:
            return f'Файл больше {limit // (1024 * 1024)} МБ. Уменьшите его или разделите на части.'
        return None
    if not extension:
        return 'У файла нет расширения. Загрузите PDF, изображение, видео или документ Office.'
    return (f'Файлы .{extension} загружать нельзя. '
            f'Подойдут PDF, изображения, видео, документы Office и архивы.')


def validate_upload(upload):
    """Валидатор для FileField с документами пользователей."""
    error = upload_error(upload)
    if error:
        raise ValidationError(error, code='forbidden_file_type')
