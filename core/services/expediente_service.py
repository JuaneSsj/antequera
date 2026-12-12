from django.core.exceptions import PermissionDenied
from django.http import Http404

from core.models import Client, ClientImage, Measurement

from .access_service import get_role_key, get_visible_clients, is_admin_or_superuser


def get_visible_client(*, user, client_id):
    client = get_visible_clients(
        user,
        Client.objects.select_related('perfil', 'entrenador_asignado__perfil'),
    ).filter(pk=client_id).first()
    if client is None:
        raise Http404('No se encontró el cliente solicitado.')
    return client


def _validate_write_access(*, user, client):
    if not is_admin_or_superuser(user) and get_role_key(user) != 'trainer':
        raise PermissionDenied(
            'Solo administradores o entrenadores pueden modificar el expediente.'
        )
    if not get_visible_clients(user, Client.objects.filter(pk=client.pk)).exists():
        raise Http404('No se encontró el cliente solicitado.')


def create_measurement(*, user, client, data):
    _validate_write_access(user=user, client=client)
    return Measurement.objects.create(client=client, **data)


def update_measurement(*, user, measurement, data):
    _validate_write_access(user=user, client=measurement.client)
    for field, value in data.items():
        setattr(measurement, field, value)
    measurement.save()
    return measurement


def delete_measurement(*, user, measurement):
    _validate_write_access(user=user, client=measurement.client)
    measurement.delete()


def create_client_image(*, user, client, data):
    _validate_write_access(user=user, client=client)
    return ClientImage.objects.create(client=client, **data)


def update_client_image(*, user, image, data):
    _validate_write_access(user=user, client=image.client)
    old_name = image.image.name
    for field, value in data.items():
        setattr(image, field, value)
    image.save()

    if old_name and image.image.name != old_name:
        image.image.storage.delete(old_name)
    return image


def delete_client_image(*, user, image):
    _validate_write_access(user=user, client=image.client)
    storage = image.image.storage
    name = image.image.name
    image.delete()
    if name:
        storage.delete(name)
