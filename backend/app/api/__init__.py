from fastapi import APIRouter

from app.api import (
    ai,
    appeal_statuses,
    appeals,
    auth,
    channels,
    chats,
    contacts,
    departments,
    dispatcher,
    fleet,
    knowledge,
    mailing,
    me_templates,
    notifications,
    presence,
    push,
    roles,
    settings_fields,
    templates,
    users,
    webhooks,
    ws,
)
from app.integrations.webchat import api as widget_api
from app.integrations.avito import api as avito_api

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(me_templates.router)
api_router.include_router(presence.router)
api_router.include_router(appeal_statuses.router)
api_router.include_router(channels.router)
api_router.include_router(chats.router)
api_router.include_router(appeals.router)
api_router.include_router(contacts.router)
api_router.include_router(fleet.router)
api_router.include_router(mailing.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(departments.router)
api_router.include_router(settings_fields.router)
api_router.include_router(templates.router)
api_router.include_router(dispatcher.router)
api_router.include_router(knowledge.router)
api_router.include_router(ai.router)
api_router.include_router(webhooks.router)
api_router.include_router(push.router)
api_router.include_router(notifications.router)
api_router.include_router(ws.router)
api_router.include_router(widget_api.router)
api_router.include_router(avito_api.router)
