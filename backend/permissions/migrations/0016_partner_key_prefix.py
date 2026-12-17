"""
Партнёрские ключи больше не хранятся обратимо.

Из зашифрованной копии берётся начало ключа для списков, сама копия стирается.
Проверка ключей идёт по хешу и не меняется: выданные ключи продолжают работать.
Обратного хода у стирания нет — потерянный ключ и раньше только перевыпускали.
"""

from django.db import migrations, models


def keep_prefix_only(apps, schema_editor):
    from permissions.crypto import decrypt_api_key

    PartnerAPIKey = apps.get_model('permissions', 'PartnerAPIKey')
    for key in PartnerAPIKey.objects.exclude(key_encrypted='').iterator():
        try:
            key.key_prefix = decrypt_api_key(key.key_encrypted)[:8]
        except ValueError:
            # SECRET_KEY успели сменить: ключ работает по хешу, начало неизвестно
            key.key_prefix = ''
        key.key_encrypted = ''
        key.save(update_fields=['key_prefix', 'key_encrypted'])


class Migration(migrations.Migration):

    dependencies = [
        ('permissions', '0015_alter_permission_resource'),
    ]

    operations = [
        migrations.AddField(
            model_name='partnerapikey',
            name='key_prefix',
            field=models.CharField(blank=True, default='', editable=False, max_length=8, verbose_name='Начало API ключа'),
        ),
        migrations.AlterField(
            model_name='partnerapikey',
            name='key_encrypted',
            field=models.TextField(blank=True, default='', editable=False, verbose_name='Зашифрованный API ключ (не используется)'),
        ),
        migrations.RunPython(keep_prefix_only, migrations.RunPython.noop),
    ]
