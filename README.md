# Training Home

Aplicación web para la gestión de clientes y entrenamientos personalizados.

## 🚀 Instalación y Configuración

Sigue estos pasos para clonar y ejecutar el proyecto en tu entorno local.

### 1. Clonar el Repositorio

```bash
git clone git@github.com:JuaneSsj/antequera.git
cd antequera
```

### 2. Crear Entorno Virtual

Es recomendable usar un entorno virtual para aislar las dependencias del proyecto.

**Windows:**
```bash
python -m venv venv
.\venv\Scripts\activate
```

**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Instalar Dependencias

Instala las librerías necesarias listadas en `requirements.txt`.

```bash
pip install -r requirements.txt
```

### 4. Configurar Variables de Entorno

Crea un archivo `.env` en la raíz del proyecto (basado en el archivo de ejemplo si existe, o con las siguientes variables):

```ini
DEBUG=True
SECRET_KEY=tu_clave_secreta_segura
DB_NAME=nombre_base_datos
DB_USER=usuario_base_datos
DB_PASSWORD=contraseña_base_datos
DB_HOST=localhost
DB_PORT=3306
```
*Asegúrate de tener MySQL instalado y configurado.*

### 5. Migraciones de Base de Datos

Aplica las migraciones para crear la estructura de la base de datos.

```bash
python manage.py migrate
```

### 6. Crear un Superusuario (Opcional)

Para acceder al panel de administración de Django:

```bash
python manage.py createsuperuser
```

### 7. Cargar las rutas y permisos iniciales

Ejecuta el script de semillado (se debe correr la primera vez que configuras el proyecto, o cuando se agreguen nuevas URLs/rutas) para registrar las rutas y permisos en la base de datos:

```bash
python seed_routes.py
```

> Si ya creaste el superusuario, el script intentará vincularlo a un perfil de Admin para otorgarle acceso completo.

### 8. Ejecutar el Servidor

Inicia el servidor de desarrollo.

```bash
python manage.py runserver
```

Abre tu navegador en [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

## 📋 Características Principales

- **Dashboard:** Vista general del entrenador y accesos rápidos.
- **Gestión de Clientes:** Registro, listado y detalles de clientes.
- **Seguimiento:** Registro de medidas y progreso.
- **Perfil de Entrenador:** Personalización de información pública (Bio, Redes, Contacto).
- **Branding:** Personalización de la identidad de la marca ("Training Home").

## 🛠️ Tecnologías

- Python / Django 6.1
- Django REST Framework
- MySQL
- HTML / CSS / JavaScript

## API REST

La API está disponible bajo `/api/`. Acepta autenticación de sesión y tokens DRF. Para obtener un token:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d "{\"username\":\"usuario\",\"password\":\"contraseña\"}"
```

Incluye el token en las siguientes peticiones como `Authorization: Token <token>`. Los endpoints principales son:

- `GET /api/auth/me/`: identidad, perfil y rol autenticados.
- `/api/roles/`, `/api/profiles/`, `/api/routes/`, `/api/accesses/`: catálogos de administración.
- `/api/trainers/`, `/api/clients/`, `/api/business-profile/`: entrenadores, clientes y perfil del negocio.
- `/api/clients/{id}/measurements/` y `/api/clients/{id}/images/`: expediente del cliente; las imágenes aceptan `multipart/form-data`.
- `/api/trainer-schedules/`, `/api/training-sessions/`, `/api/notification-logs/`: horarios, sesiones y notificaciones.
- `GET /api/agenda/availability/?date=YYYY-MM-DD` y `POST /api/agenda/bookings/`: consultar disponibilidad y reservar.

El acceso a clientes y expedientes se filtra por rol y asignación. Solo administradores o entrenadores autorizados pueden modificar mediciones e imágenes; los clientes pueden consultar su propio expediente.

El código de la API está separado en `core/api/` (`serializers.py`, `views.py`, `urls.py` y `permissions.py`). La lógica de dominio reutilizable permanece en `core/services/`.

## Docker local

Se requiere Docker Desktop con Docker Compose. La base local usa MySQL 8.4 porque Django 6.1 requiere MySQL 8.4 o posterior. Copia `.env.example` a `.env` solo si aún no tienes un `.env`; conserva las credenciales locales existentes y no subas `.env` al repositorio.

En Windows PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up --build
```

El servicio web queda en `http://localhost:8000/`. En otra terminal, aplica las migraciones y crea un superusuario:

```powershell
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
```

Para obtener un token y verificar la identidad autenticada:

```powershell
curl.exe -X POST "http://localhost:8000/api/auth/token/" `
  -H "Content-Type: application/json" `
  -d '{"username":"tu_usuario","password":"tu_contraseña"}'

curl.exe "http://localhost:8000/api/auth/me/" `
  -H "Authorization: Token <TOKEN>"
```

La base de datos local persiste en el volumen `mysql_data` y los archivos subidos en `media_data`. `docker compose down` conserva ambos volúmenes; `docker compose down -v` los elimina.

## Despliegue en EC2 con Aurora MySQL

Construye la misma imagen y configura en el entorno de ejecución `DEBUG=False`, una `SECRET_KEY` aleatoria, `ALLOWED_HOSTS` y `CSRF_TRUSTED_ORIGINS` con los dominios reales, además de `DB_HOST` con el endpoint del clúster Aurora y `DB_NAME`, `DB_USER`, `DB_PASSWORD` y `DB_PORT`. Verifica que la versión/compatibilidad de Aurora elegida cumpla el requisito de MySQL 8.4 de Django 6.1. Si Aurora requiere verificar TLS, proporciona `DB_SSL_CA` con la ruta al bundle CA de RDS montado en el contenedor. No despliegues el servicio `db` de Compose ni uses sus credenciales locales en AWS; almacena los secretos en un gestor de secretos y restringe el security group de Aurora al de EC2.

WhiteNoise sirve los archivos estáticos; los archivos subidos (`MEDIA_ROOT`) deben persistirse en un volumen de EC2/EBS o almacenarse en un servicio como S3, ya que no forman parte del almacenamiento de Aurora.
