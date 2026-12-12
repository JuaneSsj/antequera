from rest_framework.permissions import BasePermission

from ..models import Client, ClientImage, Measurement, NotificationLog, Profile, Trainer, TrainerSchedule, TrainingSession
from ..services.access_service import get_profile, get_role_key, is_admin_or_superuser


def _is_admin(user):
    return is_admin_or_superuser(user)


def _has_recognized_role(user):
    return _is_admin(user) or get_role_key(user) in {'trainer', 'client'}


def _client_for_object(obj):
    if isinstance(obj, Client):
        return obj
    if isinstance(obj, (Measurement, ClientImage)):
        return obj.client
    if isinstance(obj, TrainingSession):
        return obj.cliente
    if isinstance(obj, NotificationLog):
        return obj.sesion.cliente
    return None


def _trainer_for_object(obj):
    if isinstance(obj, Trainer):
        return obj
    if isinstance(obj, TrainerSchedule):
        return obj.entrenador
    if isinstance(obj, (Measurement, ClientImage)):
        return obj.client.entrenador_asignado
    if isinstance(obj, TrainingSession):
        return obj.entrenador
    if isinstance(obj, NotificationLog):
        return obj.sesion.entrenador
    return None


class IsAdminOrSuperuser(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and _is_admin(request.user))

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)


class IsTrainer(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and get_role_key(request.user) == 'trainer'
        )

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)


class IsClient(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and get_role_key(request.user) == 'client'
        )

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)


class IsOwnerOrAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and _has_recognized_role(request.user))

    def has_object_permission(self, request, view, obj):
        if _is_admin(request.user):
            return True

        profile = obj if isinstance(obj, Profile) else getattr(obj, 'perfil', None)
        return bool(
            profile
            and profile.usuario_id == request.user.pk
            and get_role_key(request.user) in {'trainer', 'client'}
        )


class IsClientOwnerOrAssignedTrainerOrAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and _has_recognized_role(request.user))

    def has_object_permission(self, request, view, obj):
        if _is_admin(request.user):
            return True

        client = _client_for_object(obj)
        if client is None:
            return False

        role_key = get_role_key(request.user)
        if role_key == 'client':
            return client.perfil_id is not None and client.perfil.usuario_id == request.user.pk

        if role_key == 'trainer':
            profile = get_profile(request.user)
            assigned_trainer = client.entrenador_asignado
            return bool(
                profile
                and assigned_trainer
                and assigned_trainer.perfil_id == profile.pk
            )

        return False


class IsTrainerOwnerOrAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (_is_admin(request.user) or get_role_key(request.user) == 'trainer')
        )

    def has_object_permission(self, request, view, obj):
        if _is_admin(request.user):
            return True

        trainer = _trainer_for_object(obj)
        if trainer is None or get_role_key(request.user) != 'trainer':
            return False

        profile = get_profile(request.user)
        return bool(profile and trainer.perfil_id == profile.pk)


class IsAdminOrTrainer(BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (_is_admin(request.user) or get_role_key(request.user) == 'trainer')
        )

    def has_object_permission(self, request, view, obj):
        if _is_admin(request.user):
            return True

        profile = get_profile(request.user)
        if profile is None or get_role_key(request.user) != 'trainer':
            return False

        if isinstance(obj, Client):
            trainer = obj.entrenador_asignado
            return bool(trainer and trainer.perfil_id == profile.pk)

        trainer = _trainer_for_object(obj)
        return bool(trainer and trainer.perfil_id == profile.pk)


class IsAuthenticatedReadAdminWrite(BasePermission):
    def has_permission(self, request, view):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return bool(request.user and request.user.is_authenticated)
        return bool(
            request.user
            and request.user.is_authenticated
            and _is_admin(request.user)
        )
