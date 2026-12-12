from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.db import transaction

from core.models import Client, Profile, Role, Trainer

from .access_service import get_profile, get_role_key_for_profile, get_visible_clients


def visible_clients_for_user(user, queryset=None):
    return get_visible_clients(user, queryset=queryset)


def _trainer_for_profile(profile):
    trainers = list(Trainer.objects.filter(perfil=profile).order_by('pk')[:2])
    if not trainers:
        raise ValidationError('El perfil Entrenador no está vinculado a un entrenador.')
    if len(trainers) > 1:
        raise ValidationError(
            'El perfil está vinculado a varios entrenadores; la autoasignación es ambigua.'
        )
    return trainers[0]


@transaction.atomic
def create_client(*, actor, data):
    if not actor or not actor.is_authenticated:
        raise PermissionDenied('Debes iniciar sesión para crear clientes.')

    profile = get_profile(actor)
    role_key = get_role_key_for_profile(profile)
    is_admin = bool(actor.is_superuser or role_key == 'admin')

    if not is_admin and role_key != 'trainer':
        raise PermissionDenied('Solo un administrador o entrenador puede crear clientes.')
    if not is_admin and profile is None:
        raise PermissionDenied('El usuario no tiene un perfil asociado.')

    client_data = dict(data)
    username = client_data.pop('username', None)
    password = client_data.pop('password', None)
    requested_trainer = client_data.pop('entrenador_asignado', None)

    if not username or not password:
        raise ValidationError({
            'credentials': 'Se requieren nombre de usuario y contraseña para crear la cuenta.'
        })

    User = get_user_model()
    candidate_user = User(username=username, email=client_data.get('email', ''))
    validate_password(password, user=candidate_user)

    if User.objects.filter(username=username).exists():
        raise ValidationError({'username': 'Este nombre de usuario ya está en uso.'})

    if role_key == 'trainer' and not is_admin:
        assigned_trainer = _trainer_for_profile(profile)
    else:
        assigned_trainer = requested_trainer

    try:
        user = User.objects.create_user(
            username=username,
            email=client_data.get('email', ''),
            password=password,
        )
    except IntegrityError as exc:
        raise ValidationError({
            'username': 'Este nombre de usuario ya está en uso.'
        }) from exc
    client_role, _ = Role.objects.get_or_create(nombre_rol='Cliente')
    client_profile = Profile.objects.create(
        usuario=user,
        nombre_per=client_data['full_name'],
        rol=client_role,
    )
    return Client.objects.create(
        perfil=client_profile,
        entrenador_asignado=assigned_trainer,
        **client_data,
    )


def archive_client(client):
    if client.is_active:
        client.is_active = False
        client.save(update_fields=['is_active'])
    return client


def toggle_client_archive(client):
    client.is_active = not client.is_active
    client.save(update_fields=['is_active'])
    return client
