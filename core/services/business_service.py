from django.db import IntegrityError, transaction

from core.models import BusinessProfile


class BusinessProfileAlreadyExists(Exception):
    pass


def get_business_profile():
    return BusinessProfile.objects.order_by('pk').first()


def create_business_profile(*, data):
    try:
        with transaction.atomic():
            return BusinessProfile.objects.create(**data)
    except IntegrityError as exc:
        if BusinessProfile.objects.exists():
            raise BusinessProfileAlreadyExists from exc
        raise


@transaction.atomic
def update_business_profile(*, instance, data):
    locked_instance = BusinessProfile.objects.select_for_update().get(pk=instance.pk)
    for field, value in data.items():
        setattr(locked_instance, field, value)
    locked_instance.save()
    return locked_instance


@transaction.atomic
def delete_business_profile(*, instance):
    locked_instance = BusinessProfile.objects.select_for_update().get(pk=instance.pk)
    locked_instance.delete()
