import unicodedata

from core.models import Client, Profile


ROLE_ALIASES = {
    'admin': 'admin',
    'administrador': 'admin',
    'trainer': 'trainer',
    'entrenador': 'trainer',
    'client': 'client',
    'cliente': 'client',
}


def get_profile(user):
    """Return the authenticated user's application profile, or None."""
    if not user or not user.is_authenticated:
        return None
    return Profile.objects.select_related('rol').filter(usuario=user).first()


def get_role_key(user):
    """Return a canonical role key; unknown or missing roles return None."""
    profile = get_profile(user)
    return get_role_key_for_profile(profile)


def get_role_key_for_profile(profile):
    if profile is None or not profile.rol_id:
        return None

    normalized_name = unicodedata.normalize('NFKD', profile.rol.nombre_rol)
    normalized_name = ''.join(
        character for character in normalized_name if not unicodedata.combining(character)
    ).strip().casefold()
    return ROLE_ALIASES.get(normalized_name)


def get_visible_clients(user, queryset=None):
    """Filter clients by role, returning an empty queryset for unknown identities."""
    if queryset is None:
        queryset = Client.objects.all()

    if not user or not user.is_authenticated:
        return queryset.none()

    profile = get_profile(user)
    role_key = get_role_key_for_profile(profile)
    if profile is None or role_key is None:
        return queryset.none()

    if user.is_superuser or role_key == 'admin':
        return queryset
    if role_key == 'trainer':
        return queryset.filter(entrenador_asignado__perfil=profile)
    if role_key == 'client':
        return queryset.filter(perfil=profile)

    return queryset.none()


def is_admin_or_superuser(user):
    return bool(
        user
        and user.is_authenticated
        and (user.is_superuser or get_role_key(user) == 'admin')
    )
