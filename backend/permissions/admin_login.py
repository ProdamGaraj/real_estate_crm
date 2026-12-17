"""
Вход в Django-админку с теми же ограничениями, что и вход в CRM.

Лимит попыток и блокировка учётной записи работали только для входа через
API: форма админки их не знала, и пароль администратора можно было
подбирать без ограничений.
"""

from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError

from .throttles import (
    LoginRateThrottle, check_account_lockout, record_failed_login, reset_failed_logins,
)


class GuardedAdminAuthenticationForm(AdminAuthenticationForm):
    def clean(self):
        username = self.cleaned_data.get('username') or ''

        if self.request is not None and not LoginRateThrottle().allow_request(self.request, view=None):
            raise ValidationError('Слишком много попыток входа. Повторите через минуту.', code='throttled')

        locked, retry_after = check_account_lockout(username)
        if locked:
            raise ValidationError(
                f'Учётная запись временно заблокирована из-за неудачных попыток входа. '
                f'Повторите через {max(1, round((retry_after or 60) / 60))} мин.',
                code='locked')

        try:
            cleaned = super().clean()
        except ValidationError:
            if username:
                record_failed_login(username)
            raise
        reset_failed_logins(username)
        return cleaned
