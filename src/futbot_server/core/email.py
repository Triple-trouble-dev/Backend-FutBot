from fastapi_mail import ConnectionConfig, FastMail, MessageSchema, MessageType

from futbot_server.core.config import settings

conf = ConnectionConfig(
    MAIL_USERNAME=settings.mail_username,
    MAIL_PASSWORD=settings.mail_password,
    MAIL_FROM=settings.mail_from,
    MAIL_PORT=settings.mail_port,
    MAIL_SERVER=settings.mail_server,
    MAIL_STARTTLS=settings.mail_starttls,
    MAIL_SSL_TLS=settings.mail_ssl_tls,
    USE_CREDENTIALS=False,
    VALIDATE_CERTS=False,
)

fast_mail = FastMail(conf)


async def send_verification_email(email_to: str, code: str) -> None:
    html_content = f"""
    <div style="font-family: Arial, sans-serif; text-align: center;">
        <h2>Bienvenido a FutBot</h2>
        <p>Tu código de verificación es:</p>
        <h1 style="color: #4CAF50; letter-spacing: 5px;">{code}</h1>
        <p>Este código expira en 15 minutos.</p>
    </div>
    """

    message = MessageSchema(
        subject="FutBot - Código de Verificación",
        recipients=[email_to],
        body=html_content,
        subtype=MessageType.html,
    )

    await fast_mail.send_message(message)


async def send_password_reset_email(email_to: str, code: str) -> None:
    html_content = f"""
    <div style="font-family: Arial, sans-serif; text-align: center;">
        <h2>Recuperación de Contraseña</h2>
        <p>Tu código de recuperación es:</p>
        <h1 style="color: #4CAF50; letter-spacing: 5px;">{code}</h1>
        <p>Este código expira en 15 minutos. Si no solicitaste este cambio, ignora este mensaje.</p>
    </div>
    """

    message = MessageSchema(
        subject="FutBot - Recuperación de Contraseña",
        recipients=[email_to],
        body=html_content,
        subtype=MessageType.html,
    )

    await fast_mail.send_message(message)
