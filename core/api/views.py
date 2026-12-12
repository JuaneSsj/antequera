from django.http import Http404
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import generics, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException
from rest_framework.authtoken.serializers import AuthTokenSerializer
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import (
    Access,
    Client,
    ClientImage,
    Measurement,
    NotificationLog,
    Profile,
    Role,
    Route,
    Trainer,
    TrainerSchedule,
    TrainingSession,
)
from .permissions import (
    IsAdminOrSuperuser,
    IsAdminOrTrainer,
    IsAuthenticatedReadAdminWrite,
    IsClientOwnerOrAssignedTrainerOrAdmin,
    IsTrainerOwnerOrAdmin,
)
from .serializers import (
    AccessSerializer,
    AgendaBookingSerializer,
    AvailabilityQuerySerializer,
    BusinessProfileSerializer,
    ClientImageSerializer,
    ClientSerializer,
    MeasurementSerializer,
    NotificationLogSerializer,
    ProfileSerializer,
    RoleSerializer,
    RouteSerializer,
    TrainerSerializer,
    TrainerScheduleSerializer,
    TrainingSessionSerializer,
    TrainingSessionStatusSerializer,
)
from ..services import agenda_service, business_service, client_service, expediente_service
from ..services.access_service import (
    get_profile,
    get_role_key,
    get_role_key_for_profile,
    is_admin_or_superuser,
)


def _raise_api_validation_error(error):
    detail = error.message_dict if hasattr(error, 'message_dict') else error.messages
    raise serializers.ValidationError(detail) from error


class RoleViewSet(viewsets.ModelViewSet):
    queryset = Role.objects.all().order_by('pk')
    serializer_class = RoleSerializer
    permission_classes = [IsAdminOrSuperuser]


class ProfileViewSet(viewsets.ModelViewSet):
    queryset = Profile.objects.select_related('usuario', 'rol').all().order_by('pk')
    serializer_class = ProfileSerializer
    permission_classes = [IsAdminOrSuperuser]


class RouteViewSet(viewsets.ModelViewSet):
    queryset = Route.objects.select_related('padre_rut').all().order_by('pk')
    serializer_class = RouteSerializer
    permission_classes = [IsAdminOrSuperuser]


class AccessViewSet(viewsets.ModelViewSet):
    queryset = Access.objects.select_related('perfil', 'ruta').all().order_by('pk')
    serializer_class = AccessSerializer
    permission_classes = [IsAdminOrSuperuser]


class TrainerViewSet(viewsets.ModelViewSet):
    serializer_class = TrainerSerializer

    def get_queryset(self):
        if is_admin_or_superuser(self.request.user):
            return Trainer.objects.select_related('perfil', 'perfil__rol').all().order_by('pk')
        if get_role_key(self.request.user) == 'trainer':
            profile = get_profile(self.request.user)
            return Trainer.objects.filter(perfil=profile).select_related(
                'perfil',
                'perfil__rol',
            ).order_by('pk')
        return Trainer.objects.none()

    def get_permissions(self):
        if self.action in {'create', 'destroy'}:
            permission_classes = [IsAdminOrSuperuser]
        else:
            permission_classes = [IsTrainerOwnerOrAdmin]
        return [permission() for permission in permission_classes]


class ClientViewSet(viewsets.ModelViewSet):
    serializer_class = ClientSerializer

    def get_queryset(self):
        queryset = Client.objects.select_related(
            'perfil',
            'perfil__usuario',
            'perfil__rol',
            'entrenador_asignado',
            'entrenador_asignado__perfil',
        ).order_by('-created_at', '-pk')
        queryset = client_service.visible_clients_for_user(self.request.user, queryset)
        if self.action == 'archived':
            return queryset.filter(is_active=False)
        if self.action in {'toggle_archive', 'destroy'}:
            return queryset
        return queryset.filter(is_active=True)

    def get_permissions(self):
        if self.action in {'create', 'destroy', 'archived', 'toggle_archive'}:
            permission_classes = [IsAdminOrTrainer]
        else:
            permission_classes = [IsClientOwnerOrAssignedTrainerOrAdmin]
        return [permission() for permission in permission_classes]

    def perform_destroy(self, instance):
        client_service.archive_client(instance)

    @action(detail=False, methods=['get'], url_path='archived')
    def archived(self, request):
        return self.list(request)

    @action(detail=True, methods=['post'], url_path='toggle-archive')
    def toggle_archive(self, request, pk=None):
        client = self.get_object()
        client_service.toggle_client_archive(client)
        return Response(self.get_serializer(client).data)


class ClientMeasurementsView(generics.ListCreateAPIView):
    serializer_class = MeasurementSerializer

    def get_permissions(self):
        permission_class = (
            IsClientOwnerOrAssignedTrainerOrAdmin
            if self.request.method == 'GET'
            else IsAdminOrTrainer
        )
        return [permission_class()]

    def get_client(self):
        return expediente_service.get_visible_client(
            user=self.request.user,
            client_id=self.kwargs['client_id'],
        )

    def get_queryset(self):
        return Measurement.objects.filter(client=self.get_client()).select_related(
            'client',
            'client__perfil',
        ).order_by('-date', '-pk')

    def perform_create(self, serializer):
        try:
            serializer.instance = expediente_service.create_measurement(
                user=self.request.user,
                client=self.get_client(),
                data=serializer.validated_data,
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)


class MeasurementDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = MeasurementSerializer

    def get_permissions(self):
        permission_class = (
            IsClientOwnerOrAssignedTrainerOrAdmin
            if self.request.method in ('GET', 'HEAD', 'OPTIONS')
            else IsAdminOrTrainer
        )
        return [permission_class()]

    def get_queryset(self):
        visible_clients = client_service.visible_clients_for_user(self.request.user)
        return Measurement.objects.filter(client__in=visible_clients).select_related(
            'client',
            'client__perfil',
            'client__entrenador_asignado__perfil',
        )

    def perform_update(self, serializer):
        try:
            serializer.instance = expediente_service.update_measurement(
                user=self.request.user,
                measurement=serializer.instance,
                data=serializer.validated_data,
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)

    def perform_destroy(self, instance):
        expediente_service.delete_measurement(user=self.request.user, measurement=instance)


class ClientImagesView(generics.ListCreateAPIView):
    serializer_class = ClientImageSerializer
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_permissions(self):
        permission_class = (
            IsClientOwnerOrAssignedTrainerOrAdmin
            if self.request.method == 'GET'
            else IsAdminOrTrainer
        )
        return [permission_class()]

    def get_client(self):
        return expediente_service.get_visible_client(
            user=self.request.user,
            client_id=self.kwargs['client_id'],
        )

    def get_queryset(self):
        return ClientImage.objects.filter(client=self.get_client()).select_related(
            'client',
            'client__perfil',
        ).order_by('-date', '-pk')

    def perform_create(self, serializer):
        try:
            serializer.instance = expediente_service.create_client_image(
                user=self.request.user,
                client=self.get_client(),
                data=serializer.validated_data,
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)


class ClientImageDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ClientImageSerializer
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_permissions(self):
        permission_class = (
            IsClientOwnerOrAssignedTrainerOrAdmin
            if self.request.method in ('GET', 'HEAD', 'OPTIONS')
            else IsAdminOrTrainer
        )
        return [permission_class()]

    def get_queryset(self):
        visible_clients = client_service.visible_clients_for_user(self.request.user)
        return ClientImage.objects.filter(client__in=visible_clients).select_related(
            'client',
            'client__perfil',
            'client__entrenador_asignado__perfil',
        )

    def perform_update(self, serializer):
        try:
            serializer.instance = expediente_service.update_client_image(
                user=self.request.user,
                image=serializer.instance,
                data=serializer.validated_data,
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)

    def perform_destroy(self, instance):
        expediente_service.delete_client_image(user=self.request.user, image=instance)


class TrainerScheduleViewSet(viewsets.ModelViewSet):
    serializer_class = TrainerScheduleSerializer

    def get_queryset(self):
        if is_admin_or_superuser(self.request.user):
            return TrainerSchedule.objects.select_related(
                'entrenador',
                'entrenador__perfil',
            ).all().order_by('day_of_week', 'start_time', 'pk')
        if get_role_key(self.request.user) == 'trainer':
            profile = get_profile(self.request.user)
            return TrainerSchedule.objects.filter(
                entrenador__perfil=profile,
            ).select_related('entrenador', 'entrenador__perfil').order_by(
                'day_of_week',
                'start_time',
                'pk',
            )
        return TrainerSchedule.objects.none()

    def get_permissions(self):
        permission_class = (
            IsTrainerOwnerOrAdmin
            if self.action in {'list', 'retrieve'}
            else IsAdminOrTrainer
        )
        return [permission_class()]

    def perform_destroy(self, instance):
        agenda_service.delete_trainer_schedule(actor=self.request.user, instance=instance)


class TrainingSessionViewSet(viewsets.ModelViewSet):
    serializer_class = TrainingSessionSerializer

    def get_queryset(self):
        role_key = get_role_key(self.request.user)
        visible_clients = client_service.visible_clients_for_user(self.request.user)
        queryset = TrainingSession.objects.select_related(
            'cliente',
            'cliente__perfil',
            'entrenador',
            'entrenador__perfil',
        )
        if is_admin_or_superuser(self.request.user):
            return queryset.all().order_by('fecha_hora', 'pk')
        if role_key == 'trainer':
            profile = get_profile(self.request.user)
            return queryset.filter(
                cliente__in=visible_clients,
                entrenador__perfil=profile,
            ).order_by('fecha_hora', 'pk')
        if role_key == 'client':
            return queryset.filter(cliente__in=visible_clients).order_by('fecha_hora', 'pk')
        return queryset.none()

    def get_permissions(self):
        if self.action in {'list', 'retrieve', 'cancel'}:
            permission_class = IsClientOwnerOrAssignedTrainerOrAdmin
        else:
            permission_class = IsAdminOrTrainer
        return [permission_class()]

    def perform_destroy(self, instance):
        try:
            agenda_service.cancel_training_session(actor=self.request.user, instance=instance)
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        session = self.get_object()
        try:
            session = agenda_service.cancel_training_session(
                actor=request.user,
                instance=session,
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)
        return Response(self.get_serializer(session).data)

    @action(detail=True, methods=['patch'], url_path='status')
    def status(self, request, pk=None):
        session = self.get_object()
        status_serializer = TrainingSessionStatusSerializer(data=request.data)
        status_serializer.is_valid(raise_exception=True)
        try:
            session = agenda_service.update_training_session_status(
                actor=request.user,
                instance=session,
                new_status=status_serializer.validated_data['estado'],
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)
        return Response(self.get_serializer(session).data)


class NotificationLogViewSet(viewsets.ModelViewSet):
    serializer_class = NotificationLogSerializer

    def get_queryset(self):
        if is_admin_or_superuser(self.request.user):
            return NotificationLog.objects.select_related(
                'sesion',
                'sesion__cliente',
                'sesion__entrenador',
            ).all().order_by('-fecha_programada', '-pk')

        role_key = get_role_key(self.request.user)
        queryset = NotificationLog.objects.select_related(
            'sesion',
            'sesion__cliente',
            'sesion__cliente__perfil',
            'sesion__entrenador',
            'sesion__entrenador__perfil',
        )
        if role_key == 'trainer':
            profile = get_profile(self.request.user)
            return queryset.filter(
                sesion__entrenador__perfil=profile,
                sesion__cliente__entrenador_asignado__perfil=profile,
            ).order_by('-fecha_programada', '-pk')
        if role_key == 'client':
            visible_clients = client_service.visible_clients_for_user(self.request.user)
            return queryset.filter(
                sesion__cliente__in=visible_clients,
            ).order_by('-fecha_programada', '-pk')
        return queryset.none()

    def get_permissions(self):
        permission_class = (
            IsClientOwnerOrAssignedTrainerOrAdmin
            if self.action in {'list', 'retrieve'}
            else IsAdminOrSuperuser
        )
        return [permission_class()]


class AgendaAvailabilityView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        query_serializer = AvailabilityQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        params = query_serializer.validated_data
        trainer = agenda_service.trainer_for_availability(
            user=request.user,
            trainer_id=params.get('trainer_id'),
        )
        slots = agenda_service.available_slots_for_trainer(
            trainer=trainer,
            target_date=params['date'],
        )
        return Response({
            'date': params['date'],
            'trainer_id': trainer.pk,
            'available_slots': slots,
        })


class AgendaBookingView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        booking_serializer = AgendaBookingSerializer(data=request.data)
        booking_serializer.is_valid(raise_exception=True)
        try:
            session = agenda_service.create_booking(
                actor=request.user,
                target_date=booking_serializer.validated_data['date'],
                start_time=booking_serializer.validated_data['time'],
            )
        except DjangoValidationError as exc:
            _raise_api_validation_error(exc)
        return Response(
            TrainingSessionSerializer(session).data,
            status=status.HTTP_201_CREATED,
        )


class BusinessProfileConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'Ya existe un perfil de negocio.'
    default_code = 'business_profile_exists'


class BusinessProfileView(APIView):
    permission_classes = [IsAuthenticatedReadAdminWrite]

    def get_object(self):
        profile = business_service.get_business_profile()
        if profile is None:
            raise Http404('No existe un perfil de negocio.')
        return profile

    def get(self, request):
        profile = self.get_object()
        return Response(BusinessProfileSerializer(profile).data)

    def post(self, request):
        serializer = BusinessProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            profile = business_service.create_business_profile(data=serializer.validated_data)
        except business_service.BusinessProfileAlreadyExists as exc:
            raise BusinessProfileConflict from exc
        return Response(
            BusinessProfileSerializer(profile).data,
            status=status.HTTP_201_CREATED,
        )

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)

    def _update(self, request, *, partial):
        profile = self.get_object()
        serializer = BusinessProfileSerializer(
            profile,
            data=request.data,
            partial=partial,
        )
        serializer.is_valid(raise_exception=True)
        profile = business_service.update_business_profile(
            instance=profile,
            data=serializer.validated_data,
        )
        return Response(BusinessProfileSerializer(profile).data)

    def delete(self, request):
        profile = self.get_object()
        business_service.delete_business_profile(instance=profile)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileAuthTokenSerializer(AuthTokenSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        profile = get_profile(data['user'])
        if profile is None:
            raise serializers.ValidationError(
                {'detail': 'El usuario no tiene un perfil asociado.'}
            )
        if get_role_key_for_profile(profile) is None:
            raise serializers.ValidationError(
                {'detail': 'El perfil del usuario tiene un rol no reconocido.'}
            )
        return data


class ObtainProfileAuthToken(ObtainAuthToken):
    serializer_class = ProfileAuthTokenSerializer


class CurrentUserView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = get_profile(request.user)
        if profile is None:
            return Response(
                {'detail': 'El usuario autenticado no tiene un perfil asociado.'},
                status=403,
            )

        if get_role_key_for_profile(profile) is None:
            return Response(
                {'detail': 'El perfil del usuario tiene un rol no reconocido.'},
                status=403,
            )

        return Response({
            'user': {
                'id': request.user.pk,
                'username': request.user.get_username(),
            },
            'role': profile.rol.nombre_rol,
            'profile': {
                'id': profile.pk,
                'name': profile.nombre_per,
            },
        })
