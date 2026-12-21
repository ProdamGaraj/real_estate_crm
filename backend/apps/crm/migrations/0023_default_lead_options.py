"""
Варианты полей-меню заявки из таблицы заказчика (лист «Sotuv varonkasi»,
20.12.2026). Записи общесистемные: их видят все компании, а правит
системный администратор в «Настройки → Заявки».

Здесь же проставляется, с какого дня заявка на своём этапе: точнее даты
последнего изменения для старых заявок ничего нет.
"""

from django.db import migrations
from django.db.models import F

# поле → [(название, английское, узбекское[, качественный])]
OPTIONS = {
    'initial_payment': [
        ('0–30 млн', '0–30 mln', '0–30 mln'),
        ('30–50 млн', '30–50 mln', '30–50 mln'),
        ('50–80 млн', '50–80 mln', '50–80 mln'),
        ('80–120 млн', '80–120 mln', '80–120 mln'),
        ('120–180 млн', '120–180 mln', '120–180 mln'),
        ('180–250 млн', '180–250 mln', '180–250 mln'),
        ('Более 250 млн', 'Over 250 mln', "250 mln dan ko'p"),
    ],
    'desired_area': [
        ('0–10 м²', '0–10 m²', '0–10 m²'),
        ('10–15 м²', '10–15 m²', '10–15 m²'),
        ('15–20 м²', '15–20 m²', '15–20 m²'),
        ('20–30 м²', '20–30 m²', '20–30 m²'),
        ('30–50 м²', '30–50 m²', '30–50 m²'),
        ('Более 50 м²', 'Over 50 m²', "50 m² dan ko'p"),
    ],
    'payment_method': [
        ('Наличные', 'Cash', 'Naqd'),
        ('Рассрочка', 'Instalments', "Bo'lib to'lash"),
        ('Ипотека', 'Mortgage', 'Ipoteka'),
    ],
    'region': [
        ('г. Ташкент', 'Tashkent city', 'Toshkent shahri'),
        ('Ташкентская область', 'Tashkent region', 'Toshkent viloyati'),
        ('Андижанская область', 'Andijan region', 'Andijon viloyati'),
        ('Бухарская область', 'Bukhara region', 'Buxoro viloyati'),
        ('Джизакская область', 'Jizzakh region', 'Jizzax viloyati'),
        ('Кашкадарьинская область', 'Kashkadarya region', 'Qashqadaryo viloyati'),
        ('Навоийская область', 'Navoi region', 'Navoiy viloyati'),
        ('Наманганская область', 'Namangan region', 'Namangan viloyati'),
        ('Самаркандская область', 'Samarkand region', 'Samarqand viloyati'),
        ('Сурхандарьинская область', 'Surkhandarya region', 'Surxondaryo viloyati'),
        ('Сырдарьинская область', 'Syrdarya region', 'Sirdaryo viloyati'),
        ('Ферганская область', 'Fergana region', "Farg'ona viloyati"),
        ('Хорезмская область', 'Khorezm region', 'Xorazm viloyati'),
        ('Республика Каракалпакстан', 'Republic of Karakalpakstan', "Qoraqalpog'iston Respublikasi"),
    ],
    'lead_quality': [
        ('Качественный', 'Qualified', 'Sifatli', True),
        ('Не понравилась локация', 'Did not like the location', 'Lokatsiya yoqmadi'),
        ('Без первого взноса', 'No down payment', "Bosh to'lovsiz"),
        ('Не взял трубку', 'Did not pick up', "Ko'tarmadi"),
        ('Не хватает бюджета', 'Budget too small', 'Budjet yetarli emas'),
        ('Оставил заявку по ошибке', 'Left by mistake', 'Adashib qoldirgan'),
        ('Неверный номер', 'Wrong number', "Noto'g'ri raqam"),
    ],
    'purchase_term': [
        ('В течение недели', 'Within a week', '1 haftada'),
        ('Через 2 недели', 'In 2 weeks', '2 haftada'),
        ('Через 1 месяц', 'In 1 month', '1 oyda'),
        ('Через 2 месяца', 'In 2 months', '2 oyda'),
        ('Через 3 месяца', 'In 3 months', '3 oyda'),
        ('Через 4 месяца', 'In 4 months', '4 oyda'),
        ('Через 5 месяцев', 'In 5 months', '5 oyda'),
        ('Через 6 месяцев', 'In 6 months', '6 oyda'),
        ('Через год', 'In a year', '1 yilda'),
    ],
    'client_type': [('A', 'A', 'A'), ('B', 'B', 'B'), ('C', 'C', 'C')],
}


def seed(apps, schema_editor):
    LeadOption = apps.get_model('crm', 'LeadOption')
    for field, rows in OPTIONS.items():
        for order, (name, name_en, name_uz, *qualified) in enumerate(rows, start=1):
            LeadOption.objects.get_or_create(company=None, field=field, name=name, defaults={
                'name_en': name_en, 'name_uz': name_uz, 'order': order * 10,
                'is_qualified': bool(qualified),
            })
    Application = apps.get_model('crm', 'Application')
    Application.objects.filter(status_changed_at__isnull=True).update(status_changed_at=F('updated_at'))


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0022_lead_fields'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
