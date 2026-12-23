# real_estate_crm/backend/apps/finances/serializers.py

from decimal import Decimal

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework import serializers
from apps.common import EmployeeNameField
from .models import Organization, Payment, PaymentType, BeneficiaryAccount
from apps.crm.serializers import ClientListSerializer

class PaymentTypeSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source='company.name', read_only=True, default=None)

    class Meta:
        model = PaymentType
        fields = '__all__'
        # Компанию проставляет представление: по профилю, а системному
        # администратору — по его выбору
        read_only_fields = ['company']

    MAX_MONTHS = 120

    def validate(self, data):
        def current(field, default):
            return data.get(field, getattr(self.instance, field, default))

        kind = current('plan_kind', '')
        months = current('plan_months', 0)
        down = Decimal(str(current('down_payment_percent', 0)))
        errors = {}
        if not Decimal(0) <= down <= Decimal(100):
            errors['down_payment_percent'] = 'Первоначальный взнос — от 0 до 100 %.'
        if months > self.MAX_MONTHS:
            errors['plan_months'] = f'Срок — не больше {self.MAX_MONTHS} месяцев.'
        if kind == PaymentType.PlanKind.INSTALLMENT and months < 1:
            errors['plan_months'] = 'Для рассрочки укажите число ежемесячных платежей — от 1.'
        if kind in (PaymentType.PlanKind.INSTALLMENT, PaymentType.PlanKind.DEFERRED) and down >= Decimal(100):
            errors['down_payment_percent'] = 'При рассрочке первоначальный взнос должен быть меньше 100 %.'
        if errors:
            raise serializers.ValidationError(errors)
        # У оплаты всей суммой срока и взноса нет; у типа без плана — никаких условий
        if kind == PaymentType.PlanKind.FULL:
            data['plan_months'] = 0
            data['down_payment_percent'] = Decimal(0)
        elif kind == '':
            data.update(plan_months=0, down_payment_percent=Decimal(0))
        return data


class OrganizationSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source='company.name', read_only=True)

    class Meta:
        model = Organization
        fields = ['id', 'company', 'company_name', 'name', 'inn', 'is_default']
        # Компанию проставляет представление, поэтому и повтор ИНН проверяет оно
        read_only_fields = ['company']


class BeneficiaryAccountSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source='company.name', read_only=True, default=None)

    class Meta:
        model = BeneficiaryAccount
        fields = '__all__'
        read_only_fields = ['company', 'created_by']

class PaymentSerializer(serializers.ModelSerializer):
    payment_type = serializers.StringRelatedField(read_only=True)
    beneficiary_account = serializers.StringRelatedField(read_only=True)
    created_by = EmployeeNameField()
    responsible_employee = EmployeeNameField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    # Клиент восстанавливал справочники поиском по названию с запасным нулём,
    # поэтому удаление типа платежа ломало правку графика
    payment_type_ref = serializers.PrimaryKeyRelatedField(source='payment_type', read_only=True)
    beneficiary_account_ref = serializers.PrimaryKeyRelatedField(
        source='beneficiary_account', read_only=True
    )
    client = ClientListSerializer(read_only=True)
    # ИСПРАВЛЕНИЕ: Заменяем прямое поле на SerializerMethodField
    deal = serializers.SerializerMethodField()
    # Взнос за бронь: по этому признаку витрины отделяют деньги броней от
    # контрактации и план-факта, а карточка сделки показывает взнос первой
    # строкой графика
    booking = serializers.PrimaryKeyRelatedField(read_only=True)
    is_booking_fee = serializers.SerializerMethodField()
    is_from_onec = serializers.SerializerMethodField()

    # Раньше это были сырые IntegerField: существование записи не проверялось,
    # принадлежность компании — тем более, а несуществующий id давал 500
    # Тип платежа необязателен: у взноса за бронь его нет — бронь не идёт
    # ни по одному плану оплаты, — а после оформления брони в сделку эта
    # строка попадает в график сделки и возвращается обратно при сохранении
    payment_type_id = serializers.PrimaryKeyRelatedField(
        queryset=PaymentType.objects.all(), source='payment_type', write_only=True,
        required=False, allow_null=True
    )
    beneficiary_account_id = serializers.PrimaryKeyRelatedField(
        queryset=BeneficiaryAccount.objects.all(), source='beneficiary_account', write_only=True
    )
    responsible_employee_id = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), source='responsible_employee',
        write_only=True, required=False, allow_null=True
    )

    class Meta:
        model = Payment
        fields = [
            'id', 'amount', 'currency', 'method', 'due_date', 'payment_date',
            'status', 'status_display', 'created_at', 'payment_type', 'beneficiary_account',
            'created_by', 'responsible_employee', 'payment_type_id',
            'beneficiary_account_id', 'responsible_employee_id', 'client', 'deal',
            'payment_type_ref', 'beneficiary_account_ref',
            'entered_amount', 'entered_currency', 'entered_rate',
            'booking', 'is_booking_fee', 'is_transferred', 'plan_line', 'is_from_onec',
        ]
        # Исходный ввод заполняет сервер при пересчёте графика, а не клиент
        # `deal` сервер проставляет сам при создании графика. В запросе поле
        # молча игнорировалось, а ответ приходил 200 — тот же обман, что был
        # с компанией проекта: «ОК» без изменений
        read_only_fields = ['created_at', 'status_display', 'client', 'status', 'booking', 'is_transferred', 'plan_line',
                            'deal', 'entered_amount', 'entered_currency', 'entered_rate']

    def get_is_booking_fee(self, obj):
        return obj.booking_id is not None

    def get_is_from_onec(self, obj):
        return obj.receipt_id is not None

    def validate_responsible_employee_id(self, value):
        """
        Ответственный — сотрудник своей компании.

        Рядом стоящие `payment_type_id` и `beneficiary_account_id`
        проверяются, а это поле принимало любого пользователя системы.
        """
        if value is None:
            return value
        request_user = self.context['request'].user
        if request_user.is_superuser:
            return value
        profile = getattr(request_user, 'profile', None)
        if profile is None or profile.is_system_admin or not profile.company:
            return value
        employee_profile = getattr(value, 'profile', None)
        if employee_profile is None or employee_profile.company_id != profile.company_id:
            raise serializers.ValidationError('Сотрудник не принадлежит вашей компании.')
        return value

    def validate_payment_type_id(self, value):
        """Тип платежа — своей компании или общесистемный."""
        request = self.context.get('request')
        if request is None or value is None:
            return value
        from permissions.reference_scope import is_admin

        user = request.user
        if is_admin(user):
            return value
        profile = getattr(user, 'profile', None)
        if value.company_id is not None and (
            profile is None or value.company_id != profile.company_id
        ):
            raise serializers.ValidationError('Тип платежа недоступен.')
        return value

    def validate_beneficiary_account_id(self, value):
        """Счёт получателя должен принадлежать компании пользователя."""
        request = self.context.get('request')
        if request is None or value is None:
            return value
        user = request.user
        if user.is_superuser:
            return value
        profile = getattr(user, 'profile', None)
        if profile is None or profile.is_system_admin:
            return value
        if value.company_id and profile.company_id and value.company_id != profile.company_id:
            raise serializers.ValidationError('Счёт получателя недоступен.')
        return value

    def validate(self, data):
        data = super().validate(data)
        instance = self.instance
        if instance is None:
            if data.get('method') == Payment.PaymentMethod.TRANSFER:
                raise serializers.ValidationError({'method': 'Перенос между договорами проводится в 1С.'})
            return data

        # По проведённому платежу деньги уже прошли: менять сумму, срок и
        # валюту нельзя, иначе график расходится с договором в обход проверок.
        # Отменённый платёж (сделка отменена или расторгнута) правке тоже
        # не подлежит: его сумма осталась историей несостоявшегося договора
        locked_statuses = (
            Payment.PaymentStatus.PAID,
            Payment.PaymentStatus.TO_BE_RETURNED,
            Payment.PaymentStatus.RETURNED,
            Payment.PaymentStatus.CANCELLED,
        )
        if data.get('method') == Payment.PaymentMethod.TRANSFER != instance.method:
            raise serializers.ValidationError({'method': 'Перенос между договорами проводится в 1С.'})
        # Оплаты ведёт 1С: отметка в CRM разошлась бы с ней
        if 'payment_date' in data and data['payment_date'] != instance.payment_date:
            from .receipts import manual_payments_locked

            # Ошибочную ручную отметку снять можно: пока она стоит, поступления
            # из 1С по этой сделке не раскладываются
            undo = data['payment_date'] is None and instance.receipt_id is None
            if not undo and manual_payments_locked(instance.deal):
                raise serializers.ValidationError({
                    'payment_date': 'Оплаты по этой сделке ведутся в 1С: внесите или исправьте платёж там.'
                })
        # Отметить оплату по недействующей сделке нельзя: деньги по такой
        # сделке уже не принимаются, остаётся только возврат
        payment_date = data.get('payment_date', ...)
        if payment_date is not ... and payment_date and not instance.payment_date:
            from apps.deals.models import Deal

            deal = instance.deal
            if deal and deal.status in (Deal.DealStatus.CANCELLED, Deal.DealStatus.TERMINATED):
                raise serializers.ValidationError({
                    'payment_date': (
                        f'Сделка {deal.get_status_display().lower()} — '
                        f'отметить оплату по ней нельзя.'
                    )
                })
            if payment_date > timezone.localdate():
                raise serializers.ValidationError({
                    'payment_date': 'Дата оплаты не может быть в будущем.'
                })

        if instance.status in locked_statuses:
            protected = {'amount': 'сумму', 'due_date': 'срок оплаты', 'currency': 'валюту'}
            changed = [
                label for field, label in protected.items()
                if field in data and data[field] != getattr(instance, field)
            ]
            if changed:
                hint = (' Сначала отмените оплату.'
                        if instance.status != Payment.PaymentStatus.CANCELLED else '')
                raise serializers.ValidationError(
                    f'Нельзя изменить {", ".join(changed)} платежа со статусом '
                    f'«{instance.get_status_display()}».{hint}'
                )
        return data

    # ИСПРАВЛЕНИЕ: Добавляем метод для сериализации сделки
    def get_deal(self, obj):
        """
        Сделка платежа — только своими полями, без клиента и объекта.

        Здесь создавался полный `DealListSerializer` на каждый платёж. У сделки
        с графиком на 18 месяцев одна и та же сделка разворачивалась 18 раз, а
        в карточке сделки каждая строка графика везла ссылку на саму эту сделку.
        Вложенный `property` выводился через `str(Property)` и тянул дом с
        проектом. Список платежей весил 822 КБ и собирался полсекунды, хотя
        клиентская часть берёт отсюда только `id` и `status`
        (ссылка на сделку и признак расторжения).
        """
        if obj.deal_id is None:
            return None
        deal = obj.deal
        return {
            'id': deal.id,
            'status': deal.status,
            'contract_number': deal.contract_number,
            'contract_price': deal.contract_price,
            'currency': deal.currency,
        }


class PaymentDetailSerializer(PaymentSerializer):
    """
    Расширенный сериализатор для детального просмотра платежа.
    """
    class Meta(PaymentSerializer.Meta):
        pass


class PaymentRowSerializer(serializers.ModelSerializer):
    """
    Строка списка «Финансы» — только то, что показывает таблица.

    Полный `PaymentSerializer` отдаёт 24 поля: вложенного клиента целиком,
    вложенную сделку, исходную сумму ввода, счёт получателя, двух сотрудников,
    ссылки на справочники. Таблица из них использует девять значений, а
    остальное собиралось для каждой строки. На выдаче в 5400 платежей на это
    уходило около 2,5 секунды — и почти всё это время считал Python, а не база
    (запросов к базе 11, из них 37 мс).

    Отдельный сериализатор нужен именно списку: `PaymentSerializer` остаётся
    у карточки платежа, у графика в карточке сделки и у сохранения графика —
    там нужны все поля, и их правит пользователь.
    """

    client = serializers.SerializerMethodField()
    deal = serializers.SerializerMethodField()
    payment_type = serializers.StringRelatedField(read_only=True)
    # Сотрудники остаются в списке: заказчику важно видеть в нём ФИО, а не
    # логин (см. test_payment_list_shows_employee_name_not_login). Таблица на
    # экране их не показывает, но убирать поля из ответа нельзя
    created_by = EmployeeNameField()
    responsible_employee = EmployeeNameField()

    class Meta:
        model = Payment
        fields = ['id', 'client', 'deal', 'amount', 'currency', 'due_date', 'payment_date', 'created_at',
                  'status', 'payment_type', 'created_by', 'responsible_employee']

    def get_client(self, obj):
        if obj.client_id is None:
            return None
        return {'id': obj.client_id, 'full_name': obj.client.full_name}

    def get_deal(self, obj):
        # status — для пометки расторгнутых договоров
        if obj.deal_id is None:
            return None
        return {'id': obj.deal_id, 'status': obj.deal.status}