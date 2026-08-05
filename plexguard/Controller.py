import logging

import uvicorn
from starlette.background import BackgroundTask
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from plexguard.TelegramNotificationService import TelegramNotificationService
from plexguard.TorrentCleanerService import TorrentCleanerService

logger = logging.getLogger(__name__)

# Inizializza i servizi
torrent_cleaner = TorrentCleanerService()
telegram_notifier = TelegramNotificationService()


def _is_test_event(data):
    """Sonarr/Radarr send a reduced payload when testing a webhook."""
    return str(data.get("eventType", "")).lower() == "test"


async def _process_imported_in_background(data):
    """Run the delayed Plex lookup without keeping the webhook request open."""
    try:
        await telegram_notifier.process_imported(data)
    except Exception:
        logger.exception("Errore durante l'elaborazione in background dell'import")


async def downloading(request: Request):
    """Webhook di Sonarr: Notifica il download in corso."""
    data = await request.json()
    logger.info("DATA: %s", data)
    if _is_test_event(data):
        logger.info("Test webhook ricevuto su /downloading")
        return JSONResponse({"status": "OK", "result": "Test webhook ricevuto"})

    torrent_cleaner.clean_torrents()
    result = telegram_notifier.process_downloading(data)
    return JSONResponse({"status": "OK", "result": result})


async def imported(request: Request):
    """Webhook di Sonarr: Verifica se è stata aggiunta una nuova lingua."""
    data = await request.json()
    logger.info("DATA: %s", data)
    if _is_test_event(data):
        logger.info("Test webhook ricevuto su /imported")
        return JSONResponse({"status": "OK", "result": "Test webhook ricevuto"})

    torrent_cleaner.clean_torrents()
    return JSONResponse(
        {"status": "OK", "result": "Import ricevuto; elaborazione avviata"},
        background=BackgroundTask(_process_imported_in_background, data),
    )


routes = [
    Route("/downloading", endpoint=downloading, methods=["POST"]),
    Route("/imported", endpoint=imported, methods=["POST"]),
]

app = Starlette(debug=False, routes=routes)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=5001)
