from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.db import transaction
from django.utils import timezone

from core.choices import SESSION_STATUS_CHOICES
from core.models import (
    Client,
    Trainer,
    TrainerSchedule,
    TrainingSession,
)

from .access_service import (
    get_profile,
    get_role_key,
    get_visible_clients,
    is_admin_or_superuser,
)


SESSION_DURATION = timedelta(hours=1)
RESERVED_SESSION_STATES = ('Pendiente', 'Finalizado', 'Reprogramado')
ALLOWED_STATUS_TRANSITIONS = {
    'Pendiente': {'Cancelado', 'Finalizado', 'Reprogramado'},
    'Reprogramado': {'Pendiente', 'Cancelado', 'Finalizado'},
    'Cancelado': set(),
    'Finalizado': set(),
}


def _localize_datetime(value):
    if not settings.USE_TZ:
        return value.replace(tzinfo=None) if timezone.is_aware(value) else value
    current_timezone = timezone.get_current_timezone()
    if timezone.is_naive(value):
        return timezone.make_aware(value, current_timezone)
    return timezone.localtime(value, current_timezone)


def _trainer_for_profile(profile):
    trainers = list(Trainer.objects.filter(perfil=profile).order_by('pk')[:2])
    if not trainers:
        raise ValidationError('El perfil no está vinculado a un entrenador.')
    if len(trainers) > 1:
        raise ValidationError(
            'El perfil está vinculado a varios entrenadores; indica cuál consultar.'
        )
    return trainers[0]


def _client_for_user(user):
    profile = get_profile(user)
    if get_role_key(user) != 'client' or profile is None:
        raise PermissionDenied('Solo un cliente autenticado puede reservar sesiones.')

    clients = list(
        Client.objects.filter(perfil=profile)
        .select_related('entrenador_asignado', 'entrenador_asignado__perfil')[:2]
    )
    if not clients:
        raise ValidationError('La cuenta no está vinculada a un cliente.')
    if len(clients) > 1:
        raise ValidationError(
            'La cuenta está vinculada a varios clientes; no se puede reservar automáticamente.'
        )
    return clients[0]


def trainer_for_availability(*, user, trainer_id=None):
    role_key = get_role_key(user)
    profile = get_profile(user)

    if role_key == 'client':
        if trainer_id is not None:
            raise PermissionDenied('El cliente no puede seleccionar otro entrenador.')
        client = _client_for_user(user)
        if client.entrenador_asignado is None:
            raise ValidationError('El cliente no tiene un entrenador asignado.')
        return client.entrenador_asignado

    if role_key == 'trainer':
        trainers = Trainer.objects.filter(perfil=profile)
        if trainer_id is not None:
            trainer = trainers.filter(pk=trainer_id).first()
            if trainer is None:
                raise PermissionDenied('Solo puedes consultar tu propia disponibilidad.')
            return trainer
        return _trainer_for_profile(profile)

    if is_admin_or_superuser(user):
        if trainer_id is None:
            raise ValidationError('El administrador debe indicar trainer_id.')
        trainer = Trainer.objects.filter(pk=trainer_id).first()
        if trainer is None:
            raise Http404('No se encontró el entrenador solicitado.')
        return trainer

    raise PermissionDenied('No tienes un rol válido para consultar disponibilidad.')


def _available_slot_datetimes(
    *,
    trainer,
    target_date,
    schedules=None,
    exclude_session_id=None,
):
    if target_date < timezone.localdate():
        return []

    if schedules is None:
        schedules = list(
            TrainerSchedule.objects.filter(
                entrenador=trainer,
                day_of_week=target_date.weekday(),
            ).order_by('start_time', 'pk')
        )

    day_start = _localize_datetime(datetime.combine(target_date, time.min))
    day_end = _localize_datetime(datetime.combine(target_date + timedelta(days=1), time.min))
    sessions = TrainingSession.objects.filter(
        entrenador=trainer,
        estado__in=RESERVED_SESSION_STATES,
        fecha_hora__gte=day_start - SESSION_DURATION,
        fecha_hora__lt=day_end,
    )
    if exclude_session_id is not None:
        sessions = sessions.exclude(pk=exclude_session_id)
    occupied_starts = [
        _localize_datetime(session.fecha_hora)
        for session in sessions.only('fecha_hora')
    ]

    now = _localize_datetime(timezone.now())
    slots_by_time = {}
    for schedule in schedules:
        slot_start = _localize_datetime(datetime.combine(target_date, schedule.start_time))
        schedule_end = _localize_datetime(datetime.combine(target_date, schedule.end_time))
        while slot_start + SESSION_DURATION <= schedule_end:
            slot_end = slot_start + SESSION_DURATION
            overlaps_session = any(
                occupied_start < slot_end
                and occupied_start + SESSION_DURATION > slot_start
                for occupied_start in occupied_starts
            )
            if slot_start > now and not overlaps_session:
                slots_by_time[slot_start.strftime('%H:%M')] = slot_start
            slot_start += SESSION_DURATION

    return sorted(slots_by_time.values())


def available_slots_for_trainer(*, trainer, target_date):
    return [
        slot.strftime('%H:%M')
        for slot in _available_slot_datetimes(trainer=trainer, target_date=target_date)
    ]


def _require_visible_client(*, actor, client):
    visible_client = get_visible_clients(
        actor,
        Client.objects.filter(pk=client.pk),
    ).exists()
    if not visible_client:
        raise Http404('No se encontró el cliente solicitado.')


def _require_trainer_or_admin(*, actor, client, trainer):
    role_key = get_role_key(actor)
    is_admin = is_admin_or_superuser(actor)
    if not is_admin and role_key != 'trainer':
        raise PermissionDenied('Solo administradores o entrenadores pueden gestionar sesiones.')
    _require_visible_client(actor=actor, client=client)
    if client.entrenador_asignado_id is None or client.entrenador_asignado_id != trainer.pk:
        raise ValidationError(
            'La sesión debe usar el entrenador asignado al cliente.'
        )
    if not is_admin:
        profile = get_profile(actor)
        if profile is None or trainer.perfil_id != profile.pk:
            raise Http404('No se encontró la sesión solicitada.')


def _assert_slot_available(*, trainer, starts_at, exclude_session_id=None):
    local_start = _localize_datetime(starts_at)
    if local_start.second or local_start.microsecond:
        raise ValidationError({'fecha_hora': 'La sesión debe iniciar en una franja exacta.'})

    schedules = list(
        TrainerSchedule.objects.select_for_update()
        .filter(entrenador=trainer, day_of_week=local_start.weekday())
        .order_by('start_time', 'pk')
    )
    slots = _available_slot_datetimes(
        trainer=trainer,
        target_date=local_start.date(),
        schedules=schedules,
        exclude_session_id=exclude_session_id,
    )
    if local_start not in slots:
        raise ValidationError(
            {'fecha_hora': 'La franja no está disponible o se superpone con otra sesión.'}
        )
    return local_start


@transaction.atomic
def create_booking(*, actor, target_date, start_time):
    client = _client_for_user(actor)
    trainer = client.entrenador_asignado
    if trainer is None:
        raise ValidationError('El cliente no tiene un entrenador asignado.')

    starts_at = _localize_datetime(datetime.combine(target_date, start_time))
    if start_time.second or start_time.microsecond:
        raise ValidationError({'time': 'La hora debe coincidir con una franja de una hora.'})
    _require_visible_client(actor=actor, client=client)
    starts_at = _assert_slot_available(trainer=trainer, starts_at=starts_at)
    return TrainingSession.objects.create(
        cliente=client,
        entrenador=trainer,
        fecha_hora=starts_at,
        estado='Pendiente',
    )


@transaction.atomic
def create_training_session(*, actor, data):
    client = data['cliente']
    trainer = data['entrenador']
    _require_trainer_or_admin(actor=actor, client=client, trainer=trainer)
    starts_at = _assert_slot_available(
        trainer=trainer,
        starts_at=data['fecha_hora'],
    )
    return TrainingSession.objects.create(
        cliente=client,
        entrenador=trainer,
        fecha_hora=starts_at,
        estado='Pendiente',
    )


def _require_session_manager(*, actor, session):
    _require_trainer_or_admin(
        actor=actor,
        client=session.cliente,
        trainer=session.entrenador,
    )


@transaction.atomic
def update_training_session(*, actor, instance, data):
    session = TrainingSession.objects.select_for_update().select_related(
        'cliente',
        'entrenador',
    ).get(pk=instance.pk)
    _require_session_manager(actor=actor, session=session)

    starts_at = data.get('fecha_hora', session.fecha_hora)
    if _localize_datetime(starts_at) != _localize_datetime(session.fecha_hora):
        session.fecha_hora = _assert_slot_available(
            trainer=session.entrenador,
            starts_at=starts_at,
            exclude_session_id=session.pk,
        )
        session.save(update_fields=['fecha_hora'])
    return session


@transaction.atomic
def cancel_training_session(*, actor, instance):
    session = TrainingSession.objects.select_for_update().select_related(
        'cliente',
        'entrenador',
    ).get(pk=instance.pk)
    role_key = get_role_key(actor)
    if is_admin_or_superuser(actor):
        _require_session_manager(actor=actor, session=session)
    elif role_key == 'trainer':
        _require_session_manager(actor=actor, session=session)
    elif role_key == 'client':
        _require_visible_client(actor=actor, client=session.cliente)
    else:
        raise PermissionDenied('No tienes permiso para cancelar sesiones.')

    if session.estado != 'Pendiente':
        raise ValidationError(
            {'estado': 'Solo se pueden cancelar sesiones pendientes.'}
        )
    session.estado = 'Cancelado'
    session.save(update_fields=['estado'])
    return session


@transaction.atomic
def update_training_session_status(*, actor, instance, new_status):
    session = TrainingSession.objects.select_for_update().select_related(
        'cliente',
        'entrenador',
    ).get(pk=instance.pk)
    _require_session_manager(actor=actor, session=session)

    valid_statuses = dict(SESSION_STATUS_CHOICES)
    if new_status not in valid_statuses:
        raise ValidationError({'estado': 'El estado solicitado no es válido.'})
    allowed = ALLOWED_STATUS_TRANSITIONS.get(session.estado, set())
    if new_status not in allowed:
        raise ValidationError({
            'estado': f'No se permite pasar de {session.estado} a {new_status}.'
        })

    session.estado = new_status
    session.save(update_fields=['estado'])
    return session


def _trainer_for_schedule_write(*, actor, requested_trainer=None):
    role_key = get_role_key(actor)
    if role_key == 'trainer' and not is_admin_or_superuser(actor):
        profile = get_profile(actor)
        return _trainer_for_profile(profile)
    if is_admin_or_superuser(actor):
        if requested_trainer is None:
            raise ValidationError({'entrenador': 'Este campo es obligatorio para administradores.'})
        return requested_trainer
    raise PermissionDenied('Solo administradores o entrenadores pueden gestionar horarios.')


def create_trainer_schedule(*, actor, data):
    schedule_data = dict(data)
    requested_trainer = schedule_data.pop('entrenador', None)
    trainer = _trainer_for_schedule_write(
        actor=actor,
        requested_trainer=requested_trainer,
    )
    if schedule_data['start_time'] >= schedule_data['end_time']:
        raise ValidationError({'end_time': 'La hora de fin debe ser posterior al inicio.'})
    return TrainerSchedule.objects.create(entrenador=trainer, **schedule_data)


def update_trainer_schedule(*, actor, instance, data):
    schedule = TrainerSchedule.objects.select_related('entrenador__perfil').get(pk=instance.pk)
    role_key = get_role_key(actor)
    is_admin = is_admin_or_superuser(actor)
    if not is_admin:
        profile = get_profile(actor)
        if role_key != 'trainer' or profile is None or schedule.entrenador.perfil_id != profile.pk:
            raise Http404('No se encontró el horario solicitado.')

    schedule_data = dict(data)
    requested_trainer = schedule_data.pop('entrenador', None)
    if requested_trainer is not None:
        schedule.entrenador = _trainer_for_schedule_write(
            actor=actor,
            requested_trainer=requested_trainer,
        )
    for field, value in schedule_data.items():
        setattr(schedule, field, value)
    if schedule.start_time >= schedule.end_time:
        raise ValidationError({'end_time': 'La hora de fin debe ser posterior al inicio.'})
    schedule.save()
    return schedule


def delete_trainer_schedule(*, actor, instance):
    schedule = TrainerSchedule.objects.select_related('entrenador__perfil').get(pk=instance.pk)
    if not is_admin_or_superuser(actor):
        profile = get_profile(actor)
        if (
            get_role_key(actor) != 'trainer'
            or profile is None
            or schedule.entrenador.perfil_id != profile.pk
        ):
            raise Http404('No se encontró el horario solicitado.')
    schedule.delete()
