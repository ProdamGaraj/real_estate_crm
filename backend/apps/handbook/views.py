"""
Раздел «Учебник»: учебники по ролям, документы по ГОСТ, техническая документация.

Учебники видит каждый, кто вошёл в CRM. Документы — только пользователи с
правом «Просмотр» на ресурс «Документация»: в них устройство системы и
сервера, менеджеру это ни к чему.
"""

from django.contrib.auth import get_user_model
from django.core import signing
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.conf import settings
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.clickjacking import xframe_options_exempt, xframe_options_sameorigin
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from permissions.backends import can_user_perform_action

from . import catalog

TOKEN_SALT = 'crm.handbook.document'
CONTENT_TYPES = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'md': 'text/markdown; charset=utf-8',
}


def may_read_documents(user) -> bool:
    return can_user_perform_action(user, 'VIEW', 'DOCUMENTATION')


def _document_url(user, document: str, extension: str) -> str:
    """
    Ссылка на файл с подписью: просмотр PDF в окне страницы и скачивание
    браузер запрашивает сам, без токена входа в заголовке.
    """
    token = signing.dumps([user.pk, document, extension], salt=TOKEN_SALT)
    return f'handbook/documents/{document}.{extension}?token={token}'


class HandbookView(APIView):
    """GET /api/handbook/ — оглавление раздела."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        allowed = may_read_documents(request.user)
        documents = []
        if allowed:
            for document in catalog.DOCUMENTS.values():
                files = [{
                    'type': extension, 'size': path.stat().st_size,
                    'url': _document_url(request.user, document.id, extension),
                } for extension in document.files if (path := catalog.document_file(document.id, extension))]
                if files:
                    documents.append({'id': document.id, 'group': document.group, 'title': document.title,
                                      'note': document.note, 'files': files})
        return Response({
            'tutorials': catalog.tutorial_list(),
            'can_view_documents': allowed,
            'documents': documents,
        })


class TutorialView(APIView):
    """GET /api/handbook/tutorials/<учебник>/<язык>/ — текст учебника."""

    permission_classes = [IsAuthenticated]

    def get(self, request, tutorial, language):
        path = catalog.tutorial_source(tutorial, language)
        if path is None:
            raise NotFound('Такого учебника нет.')
        return Response({'id': tutorial, 'language': language, 'html': path.read_text(encoding='utf-8')})


class TutorialPrintView(APIView):
    """GET /api/handbook/tutorials/<учебник>/<язык>/file/ — учебник одним файлом, для печати."""

    permission_classes = [IsAuthenticated]

    def get(self, request, tutorial, language):
        path = catalog.tutorial_print_file(tutorial, language)
        if path is None:
            raise NotFound('Такого учебника нет.')
        return FileResponse(path.open('rb'), content_type='text/html; charset=utf-8',
                            as_attachment=True, filename=path.name)


# При разработке страница открыта с другого порта, и «свой источник» для неё чужой
@method_decorator(xframe_options_exempt if settings.DEBUG else xframe_options_sameorigin, name='dispatch')
class DocumentFileView(View):
    """
    GET /api/handbook/documents/<документ>.<тип>?token= — сам файл.

    Подпись привязана к пользователю, и право проверяется заново: отобрали
    доступ — перестали открываться и уже полученные ссылки.
    """

    def get(self, request, document, extension):
        try:
            user_id, *signed = signing.loads(
                request.GET.get('token', ''), salt=TOKEN_SALT, max_age=settings.MEDIA_LINK_TTL)
        except signing.BadSignature:
            signed, user_id = None, None
        user = get_user_model().objects.filter(pk=user_id).first() if user_id else None
        if signed != [document, extension] or user is None or not may_read_documents(user):
            return HttpResponseForbidden('Ссылка недействительна или устарела. Откройте документ из раздела заново.')

        path = catalog.document_file(document, extension)
        if path is None:
            raise Http404
        response = FileResponse(
            path.open('rb'), content_type=CONTENT_TYPES[extension], filename=path.name,
            as_attachment=extension == 'docx' or 'download' in request.GET,
        )
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'private, no-store'
        return response
