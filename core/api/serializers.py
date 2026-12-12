from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from ..choices import SESSION_STATUS_CHOICES
from ..models import (
    Access,
    BusinessProfile,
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
from ..services.access_service import (
    get_role_key_for_profile,
    is_admin_or_superuser,
)


User = get_user_model()


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ('id', 'nombre_rol')


class ProfileSerializer(serializers.ModelSerializer):
    usuario = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        allow_null=True,
        required=False,
    )
    usuario_username = serializers.CharField(
        source='usuario.username',
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Profile
        fields = ('id', 'usuario', 'usuario_username', 'nombre_per', 'rol')


class RouteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Route
        fields = ('id', 'nombre_rut', 'url_rut', 'nodo_rut', 'padre_rut', 'orden_rut')


class AccessSerializer(serializers.ModelSerializer):
    class Meta:
        model = Access
        fields = ('id', 'perfil', 'ruta', 'inserta_acc', 'update_acc', 'delete_acc')


class TrainerSerializer(serializers.ModelSerializer):
    perfil = serializers.PrimaryKeyRelatedField(
        queryset=Profile.objects.select_related('rol'),
        allow_null=True,
        required=False,
    )

    class Meta:
        model = Trainer
        fields = (
            'id',
            'perfil',
            'name',
            'bio',
            'contact_info',
            'email',
            'phone',
            'profile_picture',
        )

    def validate_perfil(self, profile):
        request = self.context.get('request')
        if not is_admin_or_superuser(request.user if request else None):
            current_profile_id = self.instance.perfil_id if self.instance else None
            if profile is None or profile.pk != current_profile_id:
                raise serializers.ValidationError(
                    'Solo un administrador puede asignar el perfil del entrenador.'
                )
        if profile and get_role_key_for_profile(profile) != 'trainer':
            raise serializers.ValidationError(
                'El perfil vinculado debe tener el rol Entrenador.'
            )
        return profile


class ClientSerializer(serializers.ModelSerializer):
    age = serializers.IntegerField(read_only=True)
    user = serializers.SerializerMethodField()
    username = serializers.CharField(write_only=True, required=False)
    password = serializers.CharField(
        write_only=True,
        required=False,
        trim_whitespace=False,
        style={'input_type': 'password'},
    )
    entrenador_asignado = serializers.PrimaryKeyRelatedField(
        queryset=Trainer.objects.all(),
        allow_null=True,
        required=False,
    )

    class Meta:
        model = Client
        fields = '__all__'
        read_only_fields = ('perfil', 'is_active', 'created_at')

    def get_user(self, client):
        if client.perfil_id is None or client.perfil.usuario_id is None:
            return None
        user = client.perfil.usuario
        return {'id': user.pk, 'username': user.get_username()}

    def validate_entrenador_asignado(self, trainer):
        request = self.context.get('request')
        if not is_admin_or_superuser(request.user if request else None):
            raise serializers.ValidationError(
                'Solo un administrador puede asignar el entrenador.'
            )
        return trainer

    def validate(self, attrs):
        request = self.context.get('request')
        if self.instance is not None:
            if 'username' in attrs or 'password' in attrs:
                raise serializers.ValidationError(
                    'El usuario y la contraseña solo se aceptan al crear el cliente.'
                )
        else:
            missing = {'username', 'password'} - attrs.keys()
            if missing:
                raise serializers.ValidationError({
                    field: 'Este campo es obligatorio al crear el cliente.'
                    for field in sorted(missing)
                })

            username = attrs['username']
            if User.objects.filter(username=username).exists():
                raise serializers.ValidationError({
                    'username': 'Este nombre de usuario ya está en uso.'
                })

            candidate_user = User(
                username=username,
                email=attrs.get('email', ''),
            )
            try:
                validate_password(attrs['password'], user=candidate_user)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({'password': exc.messages}) from exc

            if request and not is_admin_or_superuser(request.user):
                if 'entrenador_asignado' in attrs:
                    raise serializers.ValidationError({
                        'entrenador_asignado': 'La asignación se determina por el usuario autenticado.'
                    })

        return attrs

    def create(self, validated_data):
        from ..services.client_service import create_client

        request = self.context.get('request')
        if request is None:
            raise serializers.ValidationError(
                'No se pudo determinar el usuario que crea el cliente.'
            )

        try:
            return create_client(actor=request.user, data=validated_data)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc


class BusinessProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = BusinessProfile
        fields = ('id', 'description', 'instagram_profile', 'tiktok_profile')
        read_only_fields = ('id',)


class MeasurementSerializer(serializers.ModelSerializer):
    imc = serializers.FloatField(read_only=True, allow_null=True)
    imc_category = serializers.CharField(read_only=True, allow_blank=True)
    basal_metabolic_rate = serializers.FloatField(read_only=True, allow_null=True)
    total_caloric_expenditure = serializers.FloatField(read_only=True, allow_null=True)

    class Meta:
        model = Measurement
        fields = '__all__'
        read_only_fields = (
            'client',
            'imc',
            'imc_category',
            'basal_metabolic_rate',
            'total_caloric_expenditure',
        )


class ClientImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClientImage
        fields = '__all__'
        read_only_fields = ('client',)


class TrainerScheduleSerializer(serializers.ModelSerializer):
    entrenador = serializers.PrimaryKeyRelatedField(
        queryset=Trainer.objects.all(),
        required=False,
    )

    class Meta:
        model = TrainerSchedule
        fields = '__all__'

    def validate_entrenador(self, trainer):
        request = self.context.get('request')
        if not is_admin_or_superuser(request.user if request else None):
            raise serializers.ValidationError(
                'El entrenador se determina por la cuenta autenticada.'
            )
        return trainer

    def validate(self, attrs):
        start_time = attrs.get(
            'start_time',
            self.instance.start_time if self.instance else None,
        )
        end_time = attrs.get(
            'end_time',
            self.instance.end_time if self.instance else None,
        )
        if start_time and end_time and start_time >= end_time:
            raise serializers.ValidationError({
                'end_time': 'La hora de fin debe ser posterior a la hora de inicio.'
            })
        return attrs

    def create(self, validated_data):
        from ..services.agenda_service import create_trainer_schedule

        request = self.context.get('request')
        if request is None:
            raise serializers.ValidationError('Se requiere una petición autenticada.')
        try:
            return create_trainer_schedule(actor=request.user, data=validated_data)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc

    def update(self, instance, validated_data):
        from ..services.agenda_service import update_trainer_schedule

        request = self.context.get('request')
        if request is None:
            raise serializers.ValidationError('Se requiere una petición autenticada.')
        try:
            return update_trainer_schedule(
                actor=request.user,
                instance=instance,
                data=validated_data,
            )
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc


class TrainingSessionSerializer(serializers.ModelSerializer):
    cliente = serializers.PrimaryKeyRelatedField(queryset=Client.objects.all())
    entrenador = serializers.PrimaryKeyRelatedField(queryset=Trainer.objects.all())
    estado = serializers.CharField(read_only=True)

    class Meta:
        model = TrainingSession
        fields = '__all__'
        read_only_fields = ('estado',)

    def validate(self, attrs):
        if self.instance:
            if 'cliente' in attrs and attrs['cliente'].pk != self.instance.cliente_id:
                raise serializers.ValidationError({
                    'cliente': 'No se puede reasignar una sesión existente.'
                })
            if 'entrenador' in attrs and attrs['entrenador'].pk != self.instance.entrenador_id:
                raise serializers.ValidationError({
                    'entrenador': 'No se puede reasignar una sesión existente.'
                })
        return attrs

    def create(self, validated_data):
        from ..services.agenda_service import create_training_session

        request = self.context.get('request')
        if request is None:
            raise serializers.ValidationError('Se requiere una petición autenticada.')
        try:
            return create_training_session(actor=request.user, data=validated_data)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc

    def update(self, instance, validated_data):
        from ..services.agenda_service import update_training_session

        request = self.context.get('request')
        if request is None:
            raise serializers.ValidationError('Se requiere una petición autenticada.')
        try:
            return update_training_session(
                actor=request.user,
                instance=instance,
                data=validated_data,
            )
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, 'message_dict') else exc.messages
            raise serializers.ValidationError(detail) from exc


class NotificationLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationLog
        fields = '__all__'


class AvailabilityQuerySerializer(serializers.Serializer):
    date = serializers.DateField()
    trainer_id = serializers.IntegerField(required=False, min_value=1)


class AgendaBookingSerializer(serializers.Serializer):
    date = serializers.DateField()
    time = serializers.TimeField(input_formats=['%H:%M'], format='%H:%M')


class TrainingSessionStatusSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(choices=SESSION_STATUS_CHOICES)
