import logging

import django_heroku
from .base import *  # noqa
import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from hubspot import HubSpot

SENTRY_DSN = os.getenv("SENTRY_DSN")
SENTRY_ENV = os.getenv("SENTRY_ENV")

ENVIRONMENT_NAME = SENTRY_ENV


if ENVIRONMENT_NAME.lower() == "staging":
    ENVIRONMENT_COLOR = "Orange"
    ENVIRONMENT_DOMAIN = "staging.mixity.io"
    DEBUG = bool(int(os.environ.get("DEBUG", "0")))
    if DEBUG:
        INSTALLED_APPS += ("debug_toolbar",)
        MIDDLEWARE = ("debug_toolbar.middleware.DebugToolbarMiddleware",) + MIDDLEWARE
        # La barre de débogage expose requêtes SQL et réglages : réservée à l'équipe (staff).
        DEBUG_TOOLBAR_CONFIG = {
            "SHOW_TOOLBAR_CALLBACK": lambda request: request.user.is_authenticated
            and request.user.is_staff
        }
else:
    ENVIRONMENT_COLOR = "Red"
    # Domaine des liens envoyés par e-mail ("www.app.mixity.io" n'existe pas dans le DNS).
    ENVIRONMENT_DOMAIN = os.environ.get("ENVIRONMENT_DOMAIN", "app.mixity.io")
    DEBUG = False

SENTRY_TRACE_SAMPLE_RATE = float(os.getenv("SENTRY_TRACE_SAMPLE_RATE", 0.2))

# Sentry
sentry_sdk.init(
    dsn=SENTRY_DSN,
    integrations=[DjangoIntegration()],
    environment=SENTRY_ENV,
    send_default_pii=True,
    release=VERSION,
    traces_sample_rate=SENTRY_TRACE_SAMPLE_RATE,  # Warning: this must be lowered if performances are deteriorating
)

# Security
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_BROWSER_XSS_FILTER = True
X_FRAME_OPTIONS = "DENY"
CSRF_COOKIE_HTTPONLY = True
# ALLOWED_HOSTS : voir plus bas, après django_heroku (qui l'écrase)
BASICAUTH_USERNAME = os.getenv("BASICAUTH_USERNAME")
BASICAUTH_PASSWORD = os.getenv("BASICAUTH_PASSWORD")
# if BASICAUTH_USERNAME and BASICAUTH_PASSWORD:
#    MIDDLEWARE = (
#        'mixity.middlewares.BasicAuthMiddleware',
#    ) + MIDDLEWARE


# Suppose we are using HTTPS
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https"
SECURE_SSL_REDIRECT = True
# HSTS : le navigateur n'utilise plus que HTTPS pour ce domaine pendant SECURE_HSTS_SECONDS.
# Commencer par une durée courte (1 jour par défaut), puis passer à 1 an (31536000) une fois
# vérifié. Sous-domaines inclus seulement si tous les sous-domaines de mixity.io sont en HTTPS.
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", 86400))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get("SECURE_HSTS_INCLUDE_SUBDOMAINS") == "1"
SECURE_HSTS_PRELOAD = False
MEDIA_ACCEL_REDIRECT = False

# Activate Django-Heroku.
django_heroku.settings(locals())

# django_heroku impose ALLOWED_HOSTS = ["*"] : l'en-tête Host n'est alors plus validé, et les liens
# des e-mails (réinitialisation de mot de passe, invitations) sont construits à partir de cet en-tête.
# On rétablit une liste explicite. Pour ajouter un domaine sans modifier le code, renseigner la
# variable d'environnement ALLOWED_HOSTS (domaines séparés par des virgules).
ALLOWED_HOSTS = [
    "app.mixity.io",
    "www.app.mixity.io",
    "staging.mixity.io",
    ".herokuapp.com",
] + [host.strip() for host in os.environ.get("ALLOWED_HOSTS", "").split(",") if host.strip()]

# La clé secrète signe les sessions : avec la valeur publique du dépôt, n'importe qui pourrait se faire
# passer pour un utilisateur connecté. On refuse de démarrer (sur Heroku, le déploiement est alors
# annulé et la version précédente continue de tourner).
if SECRET_KEY == PUBLIC_DEFAULT_SECRETS["SECRET_KEY"] or len(SECRET_KEY) < 40:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "SECRET_KEY absente ou trop faible : renseigner la variable d'environnement SECRET_KEY "
        "(au moins 40 caractères aléatoires)."
    )

# La clé de chiffrement des e-mails protège des données déjà enregistrées : la changer impose de
# les migrer. On se contente de le signaler (journaux et Sentry).
for _name, _public_value in PUBLIC_DEFAULT_SECRETS.items():
    if globals()[_name] == _public_value:
        logging.getLogger(__name__).critical(
            "%s utilise la valeur publique du dépôt : renseigner la variable d'environnement %s.",
            _name,
            _name,
        )

# Mails
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = "pro2.mail.ovh.net"
EMAIL_HOST_USER = "support@mixity.io"
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD")
EMAIL_PORT = 587
EMAIL_USE_TLS = True

# Medias
CLOUDINARY_URL = os.getenv("CLOUDINARY_URL")
MEDIA_URL = "/media/"
DEFAULT_FILE_STORAGE = "mixity.storage.FlatCloudinaryStorage"

# analytics
GOOGLE_ANALYTICS_KEY = os.environ.get("GOOGLE_ANALYTICS_KEY")
GTAG = os.environ.get("GTAG")

# hotjar
HOTJAR_SCRIPT = os.environ.get("HOTJAR_SCRIPT")

# crisp
CRISP_ID = os.environ.get("CRISP_ID")

# screeb
SCREEB_KEY = os.environ.get("SCREEB_KEY")

# user guiding
USER_GUIDING_KEY = os.environ.get("USER_GUIDING_KEY")

STRIPE_PUBLIC_KEY = os.environ.get("STRIPE_PUBLIC_KEY")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY")
stripe.api_key = STRIPE_SECRET_KEY
STRIPE_ENDPOINT_SECRET = os.environ.get("STRIPE_ENDPOINT_SECRET")
STRIPE_PRICE_ID_UNDER_50 = os.environ.get("STRIPE_PRICE_ID_UNDER_50")
STRIPE_PRICE_ID_OVER_50 = os.environ.get("STRIPE_PRICE_ID_OVER_50")

HUBSPOT_API_CLIENT = HubSpot(api_key=os.environ.get("HUBSPOT_API_KEY"))
