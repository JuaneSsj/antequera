from datetime import date, datetime, time
from io import BytesIO
import tempfile
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient, APIRequestFactory

from core.middleware import DynamicAccessMiddleware
from core.models import (
    Client,
    ClientImage,
    Measurement,
    NotificationLog,
    Profile,
    Role,
    Trainer,
    TrainerSchedule,
    TrainingSession,
)
from core.api.permissions import IsClientOwnerOrAssignedTrainerOrAdmin
from core.services.access_service import get_visible_clients


class ApiAuthenticationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='api-client', password='safe-test-password')
        role = Role.objects.create(nombre_rol='Cliente')
        self.profile = Profile.objects.create(
            usuario=self.user,
            nombre_per='Cliente de prueba',
            rol=role,
        )
        trainer_user = User.objects.create_user(username='api-trainer', password='safe-test-password')
        trainer_role = Role.objects.create(nombre_rol='Entrenador')
        trainer_profile = Profile.objects.create(
            usuario=trainer_user,
            nombre_per='Entrenador de prueba',
            rol=trainer_role,
        )
        self.trainer_user = trainer_user
        self.trainer = Trainer.objects.create(perfil=trainer_profile, name='Entrenador')
        self.client_record = Client.objects.create(
            perfil=self.profile,
            entrenador_asignado=self.trainer,
            full_name='Cliente de prueba',
            birth_date=date(2000, 1, 1),
        )
        self.client = APIClient()

    def test_me_requires_credentials(self):
        response = self.client.get('/api/auth/me/')

        self.assertIn(response.status_code, (401, 403))

    def test_existing_web_login_route_still_renders(self):
        response = self.client.get('/login/')

        self.assertEqual(response.status_code, 200)

    def test_token_authentication_returns_current_user(self):
        token_response = self.client.post(
            '/api/auth/token/',
            {'username': self.user.username, 'password': 'safe-test-password'},
            format='json',
        )

        self.assertEqual(token_response.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token_response.data["token"]}')
        response = self.client.get('/api/auth/me/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['user']['username'], self.user.username)
        self.assertEqual(response.data['role'], 'Cliente')
        self.assertEqual(response.data['profile']['id'], self.profile.pk)

    def test_session_authentication_returns_current_user(self):
        self.client.force_login(self.user)

        response = self.client.get('/api/auth/me/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['user']['username'], self.user.username)

    def test_authenticated_user_without_profile_gets_clear_forbidden_response(self):
        user_without_profile = User.objects.create_user(
            username='no-profile',
            password='safe-test-password',
        )
        self.client.force_authenticate(user=user_without_profile)

        response = self.client.get('/api/auth/me/')

        self.assertEqual(response.status_code, 403)
        self.assertIn('no tiene un perfil asociado', response.data['detail'])

    def test_user_without_profile_cannot_obtain_a_token(self):
        user_without_profile = User.objects.create_user(
            username='no-profile-token',
            password='safe-test-password',
        )

        response = self.client.post(
            '/api/auth/token/',
            {'username': user_without_profile.username, 'password': 'safe-test-password'},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('no tiene un perfil asociado', str(response.data['detail']))

    def test_user_with_unknown_role_cannot_obtain_a_token(self):
        user = User.objects.create_user(username='unknown-role-token', password='safe-test-password')
        role = Role.objects.create(nombre_rol='Invitado')
        Profile.objects.create(usuario=user, nombre_per='Invitado', rol=role)

        response = self.client.post(
            '/api/auth/token/',
            {'username': user.username, 'password': 'safe-test-password'},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('rol no reconocido', str(response.data['detail']))

    def test_unknown_role_is_denied_and_client_queryset_is_empty(self):
        user = User.objects.create_user(username='unknown-role', password='safe-test-password')
        role = Role.objects.create(nombre_rol='Invitado')
        Profile.objects.create(usuario=user, nombre_per='Invitado', rol=role)
        self.client.force_authenticate(user=user)

        response = self.client.get('/api/auth/me/')

        self.assertEqual(response.status_code, 403)
        self.assertFalse(get_visible_clients(user).exists())

    def test_client_object_permission_checks_owner_and_assigned_trainer(self):
        factory = APIRequestFactory()
        permission = IsClientOwnerOrAssignedTrainerOrAdmin()

        client_request = factory.get('/api/clients/')
        client_request.user = self.user
        trainer_request = factory.get('/api/clients/')
        trainer_request.user = self.trainer_user

        self.assertTrue(
            permission.has_object_permission(client_request, None, self.client_record)
        )
        self.assertTrue(
            permission.has_object_permission(trainer_request, None, self.client_record)
        )

    def test_superuser_without_profile_is_not_visible_as_a_client_owner(self):
        user = User.objects.create_superuser(
            username='profileless-admin',
            email='profileless-admin@example.com',
            password='safe-test-password',
        )

        self.assertFalse(get_visible_clients(user).exists())


class DynamicAccessMiddlewareApiBypassTests(SimpleTestCase):
    def test_api_path_bypasses_route_database_lookup(self):
        middleware = DynamicAccessMiddleware(lambda request: HttpResponse('ok'))
        request = RequestFactory().get('/api/auth/me/')
        request.user = AnonymousUser()

        with patch('core.middleware.Route.objects.all', side_effect=AssertionError('unexpected query')):
            response = middleware(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')

    def test_web_route_protection_remains_active(self):
        middleware = DynamicAccessMiddleware(lambda request: HttpResponse('ok'))
        request = RequestFactory().get('/clients/')
        request.user = AnonymousUser()
        route = type('RouteStub', (), {'url_rut': '/clients/'})()

        with patch('core.middleware.Route.objects.all', return_value=[route]):
            response = middleware(request)

        self.assertEqual(response.status_code, 403)


class ApiCatalogPermissionTests(TestCase):
    def setUp(self):
        admin_role = Role.objects.create(nombre_rol='Admin')
        self.admin = User.objects.create_user(username='catalog-admin', password='safe-test-password')
        Profile.objects.create(usuario=self.admin, nombre_per='Admin', rol=admin_role)

        client_role = Role.objects.create(nombre_rol='Cliente')
        self.client_user = User.objects.create_user(username='catalog-client', password='safe-test-password')
        self.client_profile = Profile.objects.create(
            usuario=self.client_user,
            nombre_per='Cliente',
            rol=client_role,
        )
        self.api = APIClient()

    def test_security_catalogs_are_admin_only(self):
        paths = ('/api/roles/', '/api/profiles/', '/api/routes/', '/api/accesses/')
        self.api.force_authenticate(user=self.client_user)

        for path in paths:
            with self.subTest(path=path, method='GET'):
                self.assertEqual(self.api.get(path).status_code, 403)
            with self.subTest(path=path, method='POST'):
                self.assertEqual(self.api.post(path, {}, format='json').status_code, 403)

        self.api.force_authenticate(user=self.admin)
        for path in paths:
            with self.subTest(path=path, role='Admin'):
                self.assertEqual(self.api.get(path).status_code, 200)

        profile_response = self.api.get(f'/api/profiles/{self.client_profile.pk}/')
        self.assertEqual(profile_response.status_code, 200)
        self.assertNotIn('password', profile_response.data)


class ApiBusinessResourceTests(TestCase):
    def setUp(self):
        trainer_role, _ = Role.objects.get_or_create(nombre_rol='Entrenador')
        client_role, _ = Role.objects.get_or_create(nombre_rol='Cliente')
        admin_role, _ = Role.objects.get_or_create(nombre_rol='Admin')

        self.trainer_user = User.objects.create_user(
            username='trainer-one',
            password='safe-test-password',
        )
        self.trainer_profile = Profile.objects.create(
            usuario=self.trainer_user,
            nombre_per='Entrenador Uno',
            rol=trainer_role,
        )
        self.trainer = Trainer.objects.create(
            perfil=self.trainer_profile,
            name='Entrenador Uno',
        )

        self.other_trainer_user = User.objects.create_user(
            username='trainer-two',
            password='safe-test-password',
        )
        self.other_trainer_profile = Profile.objects.create(
            usuario=self.other_trainer_user,
            nombre_per='Entrenador Dos',
            rol=trainer_role,
        )
        self.other_trainer = Trainer.objects.create(
            perfil=self.other_trainer_profile,
            name='Entrenador Dos',
        )

        client_user = User.objects.create_user(username='owned-client', password='safe-test-password')
        client_profile = Profile.objects.create(
            usuario=client_user,
            nombre_per='Cliente Asignado',
            rol=client_role,
        )
        self.owned_client = Client.objects.create(
            perfil=client_profile,
            entrenador_asignado=self.trainer,
            full_name='Cliente Asignado',
            birth_date=date(2000, 1, 1),
        )
        self.admin_user = User.objects.create_user(username='business-admin', password='safe-test-password')
        Profile.objects.create(
            usuario=self.admin_user,
            nombre_per='Administrador',
            rol=admin_role,
        )
        self.api = APIClient()

    def test_trainers_only_see_and_change_their_assigned_clients(self):
        self.api.force_authenticate(user=self.trainer_user)
        response = self.api.get('/api/clients/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.data['results']], [self.owned_client.pk])

        self.api.force_authenticate(user=self.other_trainer_user)
        detail_response = self.api.get(f'/api/clients/{self.owned_client.pk}/')
        update_response = self.api.patch(
            f'/api/clients/{self.owned_client.pk}/',
            {'city': 'No permitido'},
            format='json',
        )

        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(update_response.status_code, 404)

    def test_trainer_creation_autoassigns_self_and_rejects_another_trainer(self):
        self.api.force_authenticate(user=self.trainer_user)
        payload = {
            'full_name': 'Nuevo Cliente',
            'birth_date': '1998-05-12',
            'username': 'new-client-account',
            'password': 'Violet-Train_739!safe',
        }

        response = self.api.post('/api/clients/', payload, format='json')

        self.assertEqual(response.status_code, 201, response.data)
        created_client = Client.objects.get(pk=response.data['id'])
        self.assertEqual(created_client.entrenador_asignado_id, self.trainer.pk)
        self.assertTrue(created_client.perfil.usuario.check_password(payload['password']))
        self.assertNotIn('password', response.data)

        payload['username'] = 'attempted-other-trainer-client'
        payload['entrenador_asignado'] = self.other_trainer.pk
        denied_response = self.api.post('/api/clients/', payload, format='json')

        self.assertEqual(denied_response.status_code, 400)
        self.assertFalse(Client.objects.filter(full_name='Nuevo Cliente', perfil__usuario__username=payload['username']).exists())

    def test_client_delete_archives_without_deleting_and_can_be_reactivated(self):
        self.api.force_authenticate(user=self.trainer_user)

        delete_response = self.api.delete(f'/api/clients/{self.owned_client.pk}/')

        self.assertEqual(delete_response.status_code, 204)
        self.owned_client.refresh_from_db()
        self.assertFalse(self.owned_client.is_active)

        archived_response = self.api.get('/api/clients/archived/')
        self.assertEqual(archived_response.status_code, 200)
        self.assertEqual([row['id'] for row in archived_response.data['results']], [self.owned_client.pk])

        toggle_response = self.api.post(
            f'/api/clients/{self.owned_client.pk}/toggle-archive/',
            format='json',
        )
        self.assertEqual(toggle_response.status_code, 200)
        self.owned_client.refresh_from_db()
        self.assertTrue(self.owned_client.is_active)

    def test_business_profile_is_singleton_and_write_access_is_admin_only(self):
        self.api.force_authenticate(user=self.trainer_user)
        denied_create = self.api.post(
            '/api/business-profile/',
            {'description': 'No permitido'},
            format='json',
        )
        self.assertEqual(denied_create.status_code, 403)

        self.api.force_authenticate(user=self.admin_user)
        self.assertEqual(self.api.get('/api/business-profile/').status_code, 404)
        profile_data = {
            'description': 'Gimnasio',
            'instagram_profile': '',
            'tiktok_profile': '',
        }
        created = self.api.post('/api/business-profile/', profile_data, format='json')
        duplicate = self.api.post('/api/business-profile/', profile_data, format='json')

        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(duplicate.status_code, 409)

        updated = self.api.patch(
            '/api/business-profile/',
            {'description': 'Descripción actualizada'},
            format='json',
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data['description'], 'Descripción actualizada')
        self.assertEqual(
            self.api.put('/api/business-profile/', profile_data, format='json').status_code,
            200,
        )
        self.assertEqual(self.api.delete('/api/business-profile/').status_code, 204)
        self.assertEqual(self.api.get('/api/business-profile/').status_code, 404)


class ExpedienteAndAgendaApiTests(TestCase):
    future_date = date(2030, 1, 7)

    def setUp(self):
        trainer_role = Role.objects.create(nombre_rol='Entrenador')
        client_role = Role.objects.create(nombre_rol='Cliente')
        admin_role = Role.objects.create(nombre_rol='Admin')

        self.trainer_user = User.objects.create_user(
            username='phase8-trainer',
            password='safe-test-password',
        )
        self.trainer_profile = Profile.objects.create(
            usuario=self.trainer_user,
            nombre_per='Entrenador Fase 8',
            rol=trainer_role,
        )
        self.trainer = Trainer.objects.create(
            perfil=self.trainer_profile,
            name='Entrenador Fase 8',
        )

        self.other_trainer_user = User.objects.create_user(
            username='phase8-other-trainer',
            password='safe-test-password',
        )
        self.other_trainer_profile = Profile.objects.create(
            usuario=self.other_trainer_user,
            nombre_per='Otro entrenador Fase 8',
            rol=trainer_role,
        )
        self.other_trainer = Trainer.objects.create(
            perfil=self.other_trainer_profile,
            name='Otro entrenador Fase 8',
        )

        self.client_user = User.objects.create_user(
            username='phase8-client',
            password='safe-test-password',
        )
        self.client_profile = Profile.objects.create(
            usuario=self.client_user,
            nombre_per='Cliente Fase 8',
            rol=client_role,
        )
        self.client_record = Client.objects.create(
            perfil=self.client_profile,
            entrenador_asignado=self.trainer,
            full_name='Cliente Fase 8',
            birth_date=date(2000, 1, 1),
            gender='M',
        )

        self.other_client_user = User.objects.create_user(
            username='phase8-other-client',
            password='safe-test-password',
        )
        self.other_client_profile = Profile.objects.create(
            usuario=self.other_client_user,
            nombre_per='Otro cliente Fase 8',
            rol=client_role,
        )
        self.other_client = Client.objects.create(
            perfil=self.other_client_profile,
            entrenador_asignado=self.other_trainer,
            full_name='Otro cliente Fase 8',
            birth_date=date(1999, 6, 1),
        )

        self.admin_user = User.objects.create_user(
            username='phase8-admin',
            password='safe-test-password',
        )
        Profile.objects.create(
            usuario=self.admin_user,
            nombre_per='Admin Fase 8',
            rol=admin_role,
        )

        self.schedule = TrainerSchedule.objects.create(
            entrenador=self.trainer,
            day_of_week=self.future_date.weekday(),
            start_time=time(9),
            end_time=time(12),
        )
        TrainerSchedule.objects.create(
            entrenador=self.other_trainer,
            day_of_week=self.future_date.weekday(),
            start_time=time(9),
            end_time=time(12),
        )
        self.api = APIClient()

    def _new_image(self):
        image_buffer = BytesIO()
        Image.new('RGB', (1, 1), color='white').save(image_buffer, format='PNG')
        return SimpleUploadedFile(
            'progress.png',
            image_buffer.getvalue(),
            content_type='image/png',
        )

    def _session_at(self, hour, minute=0, *, client=None, trainer=None, state='Pendiente'):
        start = timezone.make_aware(
            datetime.combine(self.future_date, time(hour, minute)),
            timezone.get_current_timezone(),
        )
        return TrainingSession.objects.create(
            cliente=client or self.client_record,
            entrenador=trainer or self.trainer,
            fecha_hora=start,
            estado=state,
        )

    def test_measurement_properties_are_serialized_and_client_writes_are_denied(self):
        measurement = Measurement.objects.create(
            client=self.client_record,
            date=self.future_date,
            height=180,
            weight=80,
            activity_level='1.55',
        )
        self.api.force_authenticate(user=self.client_user)

        response = self.api.get(
            f'/api/clients/{self.client_record.pk}/measurements/',
        )

        self.assertEqual(response.status_code, 200)
        serialized = response.data['results'][0]
        self.assertAlmostEqual(serialized['imc'], measurement.imc)
        self.assertEqual(serialized['imc_category'], measurement.imc_category)
        self.assertEqual(
            serialized['basal_metabolic_rate'],
            measurement.basal_metabolic_rate,
        )
        self.assertEqual(
            serialized['total_caloric_expenditure'],
            measurement.total_caloric_expenditure,
        )
        for field in (
            'imc',
            'imc_category',
            'basal_metabolic_rate',
            'total_caloric_expenditure',
        ):
            self.assertIn(field, serialized)

        self.assertEqual(
            self.api.post(
                f'/api/clients/{self.client_record.pk}/measurements/',
                {'weight': 81},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.api.patch(
                f'/api/measurements/{measurement.pk}/',
                {'weight': 81},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.api.delete(f'/api/measurements/{measurement.pk}/').status_code,
            403,
        )
        self.assertEqual(
            self.api.get(
                f'/api/measurements/{Measurement.objects.create(client=self.other_client).pk}/'
            ).status_code,
            404,
        )

        self.api.force_authenticate(user=self.trainer_user)
        created = self.api.post(
            f'/api/clients/{self.client_record.pk}/measurements/',
            {
                'client': self.other_client.pk,
                'date': self.future_date.isoformat(),
                'weight': 82,
            },
            format='json',
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['client'], self.client_record.pk)

    def test_client_images_support_multipart_upload_and_protect_client_writes(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                self.api.force_authenticate(user=self.trainer_user)
                uploaded = self.api.post(
                    f'/api/clients/{self.client_record.pk}/images/',
                    {
                        'client': self.other_client.pk,
                        'date': self.future_date.isoformat(),
                        'notes': 'Progreso',
                        'image': self._new_image(),
                    },
                    format='multipart',
                )
                self.assertEqual(uploaded.status_code, 201, uploaded.data)
                self.assertEqual(uploaded.data['client'], self.client_record.pk)
                image_id = uploaded.data['id']

                self.api.force_authenticate(user=self.client_user)
                own_images = self.api.get(
                    f'/api/clients/{self.client_record.pk}/images/',
                )
                self.assertEqual(own_images.status_code, 200)
                self.assertEqual([item['id'] for item in own_images.data['results']], [image_id])
                self.assertEqual(
                    self.api.get(f'/api/client-images/{image_id}/').status_code,
                    200,
                )
                self.assertEqual(
                    self.api.patch(
                        f'/api/client-images/{image_id}/',
                        {'notes': 'No permitido'},
                        format='json',
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.api.delete(f'/api/client-images/{image_id}/').status_code,
                    403,
                )
                self.assertEqual(
                    self.api.get(
                        f'/api/clients/{self.other_client.pk}/images/',
                    ).status_code,
                    404,
                )
                self.assertEqual(ClientImage.objects.count(), 1)

    def test_availability_detects_overlapping_sessions_and_booking_rejects_conflicts(self):
        self.api.force_authenticate(user=self.client_user)
        availability_url = f'/api/agenda/availability/?date={self.future_date.isoformat()}'
        availability = self.api.get(availability_url)

        self.assertEqual(availability.status_code, 200)
        self.assertEqual(availability.data['available_slots'], ['09:00', '10:00', '11:00'])

        self._session_at(9, 30)
        overlapping_availability = self.api.get(availability_url)
        self.assertEqual(overlapping_availability.status_code, 200)
        self.assertEqual(overlapping_availability.data['available_slots'], ['11:00'])

        booking = self.api.post(
            '/api/agenda/bookings/',
            {'date': self.future_date.isoformat(), 'time': '11:00'},
            format='json',
        )
        self.assertEqual(booking.status_code, 201, booking.data)
        self.assertEqual(booking.data['cliente'], self.client_record.pk)
        self.assertEqual(booking.data['entrenador'], self.trainer.pk)

        conflict = self.api.post(
            '/api/agenda/bookings/',
            {'date': self.future_date.isoformat(), 'time': '11:00'},
            format='json',
        )
        self.assertEqual(conflict.status_code, 400)
        self.assertEqual(TrainingSession.objects.count(), 2)

    def test_roles_are_scoped_for_schedules_sessions_and_notifications(self):
        session = self._session_at(9)
        notification = NotificationLog.objects.create(
            sesion=session,
            fecha_programada=session.fecha_hora,
        )

        self.api.force_authenticate(user=self.trainer_user)
        schedules = self.api.get('/api/trainer-schedules/')
        self.assertEqual(schedules.status_code, 200)
        self.assertEqual(
            [item['id'] for item in schedules.data['results']],
            [self.schedule.pk],
        )
        self.assertEqual(
            self.api.get('/api/training-sessions/').data['results'][0]['id'],
            session.pk,
        )
        self.assertEqual(
            [item['id'] for item in self.api.get('/api/notification-logs/').data['results']],
            [notification.pk],
        )

        self.api.force_authenticate(user=self.other_trainer_user)
        self.assertEqual(self.api.get('/api/training-sessions/').data['results'], [])
        self.assertEqual(self.api.get('/api/notification-logs/').data['results'], [])
        self.assertEqual(
            self.api.get(f'/api/trainer-schedules/{self.schedule.pk}/').status_code,
            404,
        )
        self.assertEqual(
            self.api.get(
                f'/api/agenda/availability/?date={self.future_date.isoformat()}'
                f'&trainer_id={self.trainer.pk}'
            ).status_code,
            403,
        )

        self.api.force_authenticate(user=self.client_user)
        self.assertEqual(
            self.api.get('/api/training-sessions/').data['results'][0]['id'],
            session.pk,
        )
        self.assertEqual(
            [item['id'] for item in self.api.get('/api/notification-logs/').data['results']],
            [notification.pk],
        )
        self.assertEqual(
            self.api.post(
                f'/api/training-sessions/{session.pk}/status/',
                {'estado': 'Finalizado'},
                format='json',
            ).status_code,
            403,
        )

    def test_session_cancel_and_status_transitions_are_role_checked(self):
        session = self._session_at(9)
        self.api.force_authenticate(user=self.client_user)
        cancelled = self.api.post(
            f'/api/training-sessions/{session.pk}/cancel/',
            format='json',
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        session.refresh_from_db()
        self.assertEqual(session.estado, 'Cancelado')

        self.api.force_authenticate(user=self.trainer_user)
        session.estado = 'Pendiente'
        session.save(update_fields=['estado'])
        finished = self.api.patch(
            f'/api/training-sessions/{session.pk}/status/',
            {'estado': 'Finalizado'},
            format='json',
        )
        self.assertEqual(finished.status_code, 200, finished.data)
        self.assertEqual(finished.data['estado'], 'Finalizado')

        invalid_transition = self.api.patch(
            f'/api/training-sessions/{session.pk}/status/',
            {'estado': 'Pendiente'},
            format='json',
        )
        self.assertEqual(invalid_transition.status_code, 400)
