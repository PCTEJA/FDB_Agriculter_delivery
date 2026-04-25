import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'agridirect-dev-secret-change-in-prod-2024')
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Mail (MFA OTP + verification emails)
    MAIL_SERVER         = os.environ.get('MAIL_SERVER', 'smtp.gmail.com')
    MAIL_PORT           = int(os.environ.get('MAIL_PORT', 587))
    MAIL_USE_TLS        = True
    MAIL_USERNAME       = os.environ.get('MAIL_USERNAME', '')
    MAIL_PASSWORD       = os.environ.get('MAIL_PASSWORD', '')
    MAIL_DEFAULT_SENDER = os.environ.get('MAIL_DEFAULT_SENDER', 'noreply@agridirect.com')

    # External APIs
    UNSPLASH_ACCESS_KEY   = os.environ.get('UNSPLASH_ACCESS_KEY', '')
    MAPBOX_PUBLIC_TOKEN   = os.environ.get('MAPBOX_PUBLIC_TOKEN', '')
    STRIPE_PUBLISHABLE_KEY= os.environ.get('STRIPE_PUBLISHABLE_KEY', '')
    STRIPE_SECRET_KEY     = os.environ.get('STRIPE_SECRET_KEY', '')

    # Geolocation
    DEFAULT_DISCOVERY_RADIUS_KM = 50

    # Login security
    MAX_LOGIN_ATTEMPTS    = 3
    LOGIN_LOCKOUT_MINUTES = 30

    # JWT token lifetimes
    JWT_ACCESS_EXPIRY_MINUTES = 15
    JWT_REFRESH_EXPIRY_DAYS   = 7

    # Rate limiting
    RATE_LIMIT_ENABLED = True

    @staticmethod
    def init_app(app):
        pass


class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        'DEV_DATABASE_URL',
        'sqlite:///agridirect_dev.db'
    )
    # MySQL: 'mysql+pymysql://user:pass@localhost/agridirect'


class ProductionConfig(Config):
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL', '')
    JWT_ACCESS_EXPIRY_MINUTES = 15   # keep short in prod
    RATE_LIMIT_ENABLED = True

    @classmethod
    def init_app(cls, app):
        Config.init_app(app)


config = {
    'development': DevelopmentConfig,
    'production':  ProductionConfig,
    'default':     DevelopmentConfig,
}
